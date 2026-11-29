"""Shared helpers for calling the Claude API (frame classification, clip analysis).

- Builds requests in the shape current models expect: adaptive thinking at
  low effort (these are classification/extraction calls), room in
  max_tokens for thinking plus the JSON reply, and no sampling params.
- Turns non-retryable API errors into ClaudeFatalError with a message a user
  can act on, so detection fails visibly instead of finding "zero games".
- Reads the API key from the database at call time, so a key saved in
  Settings takes effect without restarting the app.
"""

import logging
from dataclasses import dataclass
from typing import Optional

import anthropic

from app.config import settings

logger = logging.getLogger(__name__)

# The SDK retries 408/409/429/5xx and connection errors with backoff.
# Detection sends many large image batches, so allow more than the default 2.
MAX_RETRIES = 6

# USD per million tokens (input, output). Used only for log estimates.
_PRICING = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
}

# Sonnet 5.5 supports server-side refusal fallback: a declined request is
# re-run on a fallback model inside the same call (routing chosen by the API).
_FALLBACK_MODELS = {"claude-sonnet-5-5"}
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class ClaudeFatalError(Exception):
    """A Claude API failure that retrying won't fix (bad model, key, request)."""


class ClaudeResponseError(Exception):
    """A single response that can't be used (refusal, truncated output)."""


@dataclass
class ClaudeReply:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0


def current_api_key() -> str:
    """Return the Anthropic key saved in Settings, else the configured one."""
    try:
        from app.models import AppSetting
        from app.services.crypto import decrypt_value
        from app.workers.sync_db import get_sync_db

        with get_sync_db() as session:
            row = session.query(AppSetting).filter(AppSetting.key == "anthropic_api_key").first()
            if row and row.value:
                return decrypt_value(row.value)
    except Exception as e:  # DB unavailable: fall back to the in-memory key
        logger.warning(f"Could not read saved Anthropic key: {e}")
    return settings.ANTHROPIC_API_KEY


def make_client(api_key: str) -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=api_key, max_retries=MAX_RETRIES)


def create_message(
    client: anthropic.Anthropic,
    *,
    model: str,
    system: str,
    content: list,
    max_tokens: int = 16000,
    effort: str = "low",
) -> ClaudeReply:
    """Send one user turn and return the reply's text and token usage.

    Raises ClaudeFatalError for errors that will fail every request, and
    ClaudeResponseError when this particular response can't be used.
    Other anthropic.APIError subclasses (rate limits, overload, network)
    propagate after the SDK's own retries.
    """
    params = dict(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": content}],
        output_config={"effort": effort},
    )
    try:
        if model in _FALLBACK_MODELS:
            response = client.beta.messages.create(
                betas=[_FALLBACK_BETA],
                extra_body={"fallbacks": "default"},
                **params,
            )
        else:
            response = client.messages.create(**params)
    except anthropic.NotFoundError as e:
        raise ClaudeFatalError(
            f"Claude model '{model}' is not available (it may have been retired). "
            f"Update CLAUDE_MODEL / CLAUDE_TRIAGE_MODEL. API said: {e.message}"
        ) from e
    except anthropic.AuthenticationError as e:
        raise ClaudeFatalError("Your Anthropic API key was rejected. Check it in Settings.") from e
    except anthropic.PermissionDeniedError as e:
        raise ClaudeFatalError(
            f"Your Anthropic API key doesn't have access to '{model}'. API said: {e.message}"
        ) from e
    except anthropic.BadRequestError as e:
        raise ClaudeFatalError(f"Claude rejected the request: {e.message}") from e

    stop_reason = getattr(response, "stop_reason", None)
    if stop_reason == "refusal":
        details = getattr(response, "stop_details", None)
        category = getattr(details, "category", None) if details else None
        raise ClaudeResponseError(f"Claude declined the request (category: {category})")
    if stop_reason == "max_tokens":
        raise ClaudeResponseError(f"Claude's reply was cut off at max_tokens={max_tokens}")

    # Read blocks by type: replies can start with (empty) thinking blocks.
    text = "".join(
        getattr(block, "text", "") or ""
        for block in response.content
        if getattr(block, "type", None) == "text"
    )
    usage = getattr(response, "usage", None)
    return ClaudeReply(
        text=text,
        input_tokens=(getattr(usage, "input_tokens", 0) or 0) if usage else 0,
        output_tokens=(getattr(usage, "output_tokens", 0) or 0) if usage else 0,
    )


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> Optional[float]:
    prices = _PRICING.get(model)
    if not prices:
        return None
    return (input_tokens * prices[0] + output_tokens * prices[1]) / 1_000_000
