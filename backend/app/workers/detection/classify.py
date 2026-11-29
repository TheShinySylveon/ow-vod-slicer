"""Claude Vision classification and feedback-driven prompt enhancement."""

import base64
import json
import logging
import math
import re
import threading
import time as _time
from typing import Dict, List, Optional, Tuple

import anthropic

from app.config import settings
from app.workers.sync_db import get_sync_db
from app.models import ClassificationFeedback
from app.services.claude import (
    ClaudeFatalError,
    ClaudeResponseError,
    create_message,
    current_api_key,
    estimate_cost,
    make_client,
)
from app.services.progress import update_progress
from app.workers.detection.constants import (
    ALL_STATES,
    CLASSIFY_SYSTEM,
    CLAUDE_BATCH_SIZE,
    RANK_SUMMARY_STATE,
    RESULT_STATES,
)

logger = logging.getLogger(__name__)

# If more than this share of batches fail (after SDK retries), the
# classification is unreliable: fail the job instead of guessing.
MAX_FAILED_BATCH_RATIO = 0.2


# ── Simple circuit breaker for Claude API ────────────────────────────
# Opens after FAILURE_THRESHOLD consecutive failures, stays open for
# RESET_TIMEOUT seconds before allowing a probe request through.

class _CircuitBreaker:
    """Thread-safe circuit breaker for external API calls."""

    FAILURE_THRESHOLD = 5
    RESET_TIMEOUT = 60  # seconds

    def __init__(self):
        self._lock = threading.Lock()
        self._consecutive_failures = 0
        self._opened_at: Optional[float] = None

    def record_success(self):
        with self._lock:
            self._consecutive_failures = 0
            self._opened_at = None

    def record_failure(self):
        with self._lock:
            self._consecutive_failures += 1
            if self._consecutive_failures >= self.FAILURE_THRESHOLD and self._opened_at is None:
                self._opened_at = _time.time()
                logger.warning(
                    f"Circuit breaker OPENED after {self._consecutive_failures} consecutive Claude API failures. "
                    f"Will retry after {self.RESET_TIMEOUT}s."
                )

    def is_open(self) -> bool:
        """Return True if the circuit is open (should not call API)."""
        with self._lock:
            if self._opened_at is None:
                return False
            elapsed = _time.time() - self._opened_at
            if elapsed >= self.RESET_TIMEOUT:
                # Half-open: allow one probe
                logger.info("Circuit breaker half-open — allowing probe request")
                self._opened_at = None
                self._consecutive_failures = self.FAILURE_THRESHOLD - 1
                return False
            return True

    @property
    def failures(self) -> int:
        return self._consecutive_failures


_claude_breaker = _CircuitBreaker()

# ── Classification result cache ──────────────────────────────────────
# Caches (job_id, timestamp) -> classification result during a detection
# session. Cleared when a new full detection starts. Used by re-detection
# to avoid re-classifying frames that were already classified.

_classification_cache: Dict[Tuple[str, float], Dict] = {}
_cache_lock = threading.Lock()


def cache_classifications(job_id: str, results: List[Dict]) -> None:
    """Store classification results in the cache for a given job."""
    with _cache_lock:
        for r in results:
            ts = r.get("timestamp")
            if ts is not None:
                _classification_cache[(job_id, ts)] = r


def get_cached_classifications(
    job_id: str, timestamps: List[float]
) -> Tuple[List[Dict], List[float]]:
    """Look up cached results for given timestamps.

    Returns:
        (cached_results, uncached_timestamps) — use uncached_timestamps
        to classify only the new frames.
    """
    cached = []
    uncached = []
    with _cache_lock:
        for ts in timestamps:
            key = (job_id, ts)
            if key in _classification_cache:
                cached.append(_classification_cache[key])
            else:
                uncached.append(ts)
    return cached, uncached


def clear_classification_cache(job_id: Optional[str] = None) -> None:
    """Clear the classification cache. If job_id is given, clear only that job."""
    with _cache_lock:
        if job_id is None:
            _classification_cache.clear()
        else:
            keys_to_remove = [k for k in _classification_cache if k[0] == job_id]
            for k in keys_to_remove:
                del _classification_cache[k]


def load_feedback_prompt_additions() -> str:
    """Load user feedback from DB and format as prompt additions.

    Queries all ClassificationFeedback rows (including orphaned ones where
    job_id is NULL after job deletion), groups by correction pattern,
    and builds a text block to append to CLASSIFY_SYSTEM.

    Applies time-based decay: recent corrections are weighted higher
    than stale ones when ranking patterns.
    """
    try:
        from datetime import datetime, timezone, timedelta

        with get_sync_db() as session:
            feedback_items = (
                session.query(ClassificationFeedback)
                .order_by(ClassificationFeedback.created_at.desc())
                .limit(200)
                .all()
            )

            if not feedback_items:
                return ""

            # Group by (predicted, corrected) with time-decay weighting
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            fresh_cutoff = timedelta(days=30)
            decay_horizon = timedelta(days=180)

            patterns: Dict[tuple, Dict] = {}
            for fb in feedback_items:
                key = (fb.predicted_state, fb.corrected_state)
                if key not in patterns:
                    patterns[key] = {"count": 0, "weighted_count": 0.0, "notes": []}

                # Time-decay weight: 1.0 for recent, 0.5 for old
                age = now - fb.created_at if fb.created_at else timedelta(0)
                if age <= fresh_cutoff:
                    weight = 1.0
                elif age >= decay_horizon:
                    weight = 0.5
                else:
                    weight = 0.5 + 0.5 * (1.0 - (age - fresh_cutoff) / (decay_horizon - fresh_cutoff))

                patterns[key]["count"] += 1
                patterns[key]["weighted_count"] += weight
                if fb.notes:
                    patterns[key]["notes"].append(fb.notes)

            lines = [
                "",
                "## KNOWN MISCLASSIFICATION PATTERNS (from user corrections):",
                "Pay EXTRA attention to avoid these common mistakes:",
                "",
            ]

            # Sort by weighted count (recent corrections rank higher).
            # Cap at 20 patterns to avoid bloating the Claude context window.
            MAX_PATTERNS = 20
            sorted_patterns = sorted(
                patterns.items(), key=lambda x: -x[1]["weighted_count"]
            )[:MAX_PATTERNS]

            for (predicted, corrected), info in sorted_patterns:
                lines.append(
                    f"- Do NOT classify as \"{predicted}\" when it is actually "
                    f"\"{corrected}\" — this mistake has been flagged {info['count']} time(s)."
                )
                unique_notes = list(dict.fromkeys(n for n in info["notes"] if n))[:3]
                for note in unique_notes:
                    lines.append(f"  How to tell the difference: {note}")

            prompt_addition = "\n".join(lines)

            # Hard cap on prompt addition size to avoid consuming too much
            # of Claude's context window (8000 chars ~= 2000 tokens)
            MAX_PROMPT_CHARS = 8000
            if len(prompt_addition) > MAX_PROMPT_CHARS:
                prompt_addition = prompt_addition[:MAX_PROMPT_CHARS] + "\n(... truncated)"
                logger.warning(
                    f"Feedback prompt addition truncated to {MAX_PROMPT_CHARS} chars "
                    f"(original: {len('\n'.join(lines))} chars)"
                )

            logger.info(
                f"Loaded {len(feedback_items)} feedback items, "
                f"{len(patterns)} correction patterns for prompt injection"
            )
            return prompt_addition

    except Exception as e:
        logger.warning(f"Failed to load feedback for prompt: {e}")
        return ""


def classify_frames_with_claude(
    frames: List[Tuple[int, float, str]],
    context_hint: str = "",
    job_id: Optional[str] = None,
    progress_phase: str = "classifying",
    progress_label: str = "Classifying frames with AI",
    model: Optional[str] = None,
) -> List[Dict]:
    """Send frames to Claude Vision for classification.

    Args:
        frames: List of (frame_idx, timestamp, frame_path)
        context_hint: Optional extra context for the prompt
        job_id: Optional job ID for progress reporting
        progress_phase: Phase name for progress updates
        progress_label: Human-readable label for progress updates
        model: Claude model ID (defaults to settings.CLAUDE_MODEL)

    Returns:
        List of dicts: {frame_num, timestamp, state, hero, map_name, confidence}

    Raises:
        ClaudeFatalError: no API key, a non-retryable API error (retired
            model, rejected key, bad request), or too many failed batches.
    """
    model = model or settings.CLAUDE_MODEL
    if not frames:
        return []

    api_key = current_api_key()
    if not api_key:
        raise ClaudeFatalError(
            "No Anthropic API key is set. Add one in Settings, then run detection again."
        )

    # Check circuit breaker before making API calls
    if _claude_breaker.is_open():
        raise ClaudeFatalError(
            f"The Claude API failed {_claude_breaker.failures} times in a row just now. "
            f"Wait a minute and try again."
        )

    client = make_client(api_key)
    all_results: List[Dict] = []
    total_batches = math.ceil(len(frames) / CLAUDE_BATCH_SIZE)

    # Shared failure state across the concurrent batch workers
    fatal_error: List[ClaudeFatalError] = []
    fatal_lock = threading.Lock()
    failed_batches: List[str] = []

    # Load user feedback and build enhanced prompt
    feedback_additions = load_feedback_prompt_additions()
    system_prompt = CLASSIFY_SYSTEM
    if feedback_additions:
        system_prompt = CLASSIFY_SYSTEM + "\n" + feedback_additions
        logger.info("Claude prompt enhanced with user feedback corrections")

    # Cost estimation
    est_input_tokens = len(frames) * 1600  # ~1600 tokens per image
    est_cost = estimate_cost(model, est_input_tokens, 0)
    cost_text = f", ~${est_cost:.2f}" if est_cost is not None else ""
    logger.info(
        f"Claude classification ({model}): {len(frames)} frames in {total_batches} batches "
        f"(est. ~{est_input_tokens/1000:.0f}K input tokens{cost_text})"
    )

    # ── Concurrent batch classification ────────────────────────────────
    CONCURRENT_API_CALLS = settings.CLAUDE_CONCURRENT_CALLS

    # Accumulate token usage across all batches
    _token_usage = {"input_tokens": 0, "output_tokens": 0}
    _token_lock = threading.Lock()

    def _classify_batch(batch_info):
        """Classify a single batch of frames. Returns (batch_num, results)."""
        batch, batch_num = batch_info

        # Once one batch hits a fatal error, don't spend more requests.
        if fatal_error:
            return batch_num, []

        logger.info(f"Claude batch {batch_num}/{total_batches}: {len(batch)} frames")

        content: list = []
        for i, (frame_idx, timestamp, frame_path) in enumerate(batch):
            with open(frame_path, "rb") as f:
                img_data = base64.standard_b64encode(f.read()).decode("utf-8")

            content.append({
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/jpeg",
                    "data": img_data,
                },
            })
            hrs = int(timestamp // 3600)
            mins = int((timestamp % 3600) // 60)
            secs = int(timestamp % 60)
            content.append({
                "type": "text",
                "text": f"Screenshot {i + 1} (t={hrs}:{mins:02d}:{secs:02d}, {timestamp:.1f}s)",
            })

        final_text = f"Classify all {len(batch)} screenshots above. Return JSON array."
        if context_hint:
            final_text += f"\n{context_hint}"
        content.append({"type": "text", "text": final_text})

        batch_results = []
        parse_failed = False
        response_text = ""
        try:
            reply = create_message(
                client,
                model=model,
                system=system_prompt,
                content=content,
            )
            response_text = reply.text
            with _token_lock:
                _token_usage["input_tokens"] += reply.input_tokens
                _token_usage["output_tokens"] += reply.output_tokens

            json_text = response_text.strip()
            if json_text.startswith("```"):
                lines = json_text.split("\n")
                json_text = "\n".join(lines[1:-1])

            batch_results = json.loads(json_text)
            if not isinstance(batch_results, list):
                raise json.JSONDecodeError("Expected a JSON array", json_text, 0)
            _claude_breaker.record_success()

        except ClaudeFatalError as e:
            logger.error(f"Fatal Claude API error on batch {batch_num}: {e}")
            with fatal_lock:
                if not fatal_error:
                    fatal_error.append(e)
            return batch_num, []

        except ClaudeResponseError as e:
            logger.error(f"Unusable Claude response on batch {batch_num}: {e}")
            parse_failed = True
            failed_batches.append(str(e))
            _claude_breaker.record_failure()

        except json.JSONDecodeError as e:
            logger.warning(f"JSON parse failed for batch {batch_num}, trying regex: {e}")
            logger.debug(f"Raw response (first 500 chars): {response_text[:500]}")
            json_match = re.search(r'\[.*\]', response_text, re.DOTALL)
            if json_match:
                try:
                    batch_results = json.loads(json_match.group())
                    logger.info(f"Regex extraction recovered {len(batch_results)} results")
                    _claude_breaker.record_success()
                except json.JSONDecodeError:
                    logger.error(f"Regex extraction also failed for batch {batch_num}")
                    parse_failed = True
                    failed_batches.append("unparseable JSON reply")
                    _claude_breaker.record_failure()
            else:
                logger.error(f"No JSON array found in Claude response for batch {batch_num}")
                parse_failed = True
                failed_batches.append("no JSON array in reply")
                _claude_breaker.record_failure()

        except anthropic.APIError as e:
            # Rate limits / overload / network errors that survived SDK retries
            logger.error(f"Anthropic API error on batch {batch_num}: {e}")
            parse_failed = True
            failed_batches.append(f"API error: {e}")
            _claude_breaker.record_failure()

        # Annotate results with frame metadata
        annotated = []
        for i, (frame_idx, timestamp, _) in enumerate(batch):
            if i < len(batch_results):
                result = batch_results[i]
                result["frame_num"] = frame_idx
                result["timestamp"] = timestamp
                state = result.get("state", "other")
                if state not in ALL_STATES:
                    result["state"] = "other"
                annotated.append(result)
            else:
                confidence = "parse_error" if parse_failed else "low"
                annotated.append({
                    "frame_num": frame_idx, "timestamp": timestamp,
                    "state": "other", "confidence": confidence,
                })

        state_counts: Dict[str, int] = {}
        for r in annotated:
            s = r.get("state", "?")
            state_counts[s] = state_counts.get(s, 0) + 1
        parse_tag = " [PARSE FAILED]" if parse_failed else ""
        logger.info(f"Batch {batch_num}/{total_batches} complete{parse_tag}: {state_counts}")

        return batch_num, annotated

    # Build batch list
    batches = []
    for batch_start in range(0, len(frames), CLAUDE_BATCH_SIZE):
        batch = frames[batch_start:batch_start + CLAUDE_BATCH_SIZE]
        batch_num = batch_start // CLAUDE_BATCH_SIZE + 1
        batches.append((batch, batch_num))

    # Report initial progress
    if job_id:
        update_progress(
            job_id, progress_phase, progress_label,
            current=0, total=total_batches,
            detail=f"Classifying {len(frames)} frames in {total_batches} batches ({CONCURRENT_API_CALLS} concurrent)",
        )

    # Run batches concurrently
    completed = 0
    from concurrent.futures import ThreadPoolExecutor as _BatchPool, as_completed as _as_completed
    with _BatchPool(max_workers=CONCURRENT_API_CALLS) as pool:
        futures = {pool.submit(_classify_batch, b): b[1] for b in batches}
        batch_results_map: Dict[int, list] = {}

        for future in _as_completed(futures):
            batch_num, results = future.result()
            batch_results_map[batch_num] = results
            completed += 1

            if job_id:
                update_progress(
                    job_id, progress_phase, progress_label,
                    current=completed, total=total_batches,
                    detail=f"{completed}/{total_batches} batches complete ({sum(len(v) for v in batch_results_map.values())} frames classified)",
                )

    if fatal_error:
        raise fatal_error[0]

    if total_batches and len(failed_batches) / total_batches > MAX_FAILED_BATCH_RATIO:
        raise ClaudeFatalError(
            f"{len(failed_batches)} of {total_batches} Claude requests failed, so the results "
            f"aren't reliable. Last error: {failed_batches[-1]}"
        )

    # Reassemble results in timestamp order
    for batch_num in sorted(batch_results_map.keys()):
        all_results.extend(batch_results_map[batch_num])

    # Log overall distribution
    overall: Dict[str, int] = {}
    for r in all_results:
        s = r.get("state", "?")
        overall[s] = overall.get(s, 0) + 1
    logger.info(f"Classification complete: {len(all_results)} frames — {overall}")

    # Log token usage and estimated cost
    input_tok = _token_usage["input_tokens"]
    output_tok = _token_usage["output_tokens"]
    if input_tok or output_tok:
        est_cost = estimate_cost(model, input_tok, output_tok)
        cost_text = f" (est. ${est_cost:.3f})" if est_cost is not None else ""
        logger.info(
            f"Claude API usage ({model}): {input_tok:,} input + {output_tok:,} output tokens"
            f"{cost_text}"
        )

    return all_results


def classify_two_pass(
    frames: List[Tuple[int, float, str]],
    context_hint: str = "",
    job_id: Optional[str] = None,
) -> List[Dict]:
    """Two-pass classification: cheap Haiku triage + Sonnet refinement.

    Pass 1: Classify ALL frames with the cheap triage model (Haiku).
    Pass 2: Identify transition zones (where state changes between consecutive
            frames) and re-classify those frames with the accurate model (Sonnet).

    This can reduce API cost by 60-70% for long VODs while maintaining accuracy
    on the frames that matter most (game boundaries).
    """
    if not settings.DETECTION_TWO_PASS or not settings.CLAUDE_TRIAGE_MODEL:
        return classify_frames_with_claude(
            frames, context_hint=context_hint, job_id=job_id,
        )

    logger.info(
        f"=== Two-pass classification: {len(frames)} frames ===\n"
        f"  Pass 1: {settings.CLAUDE_TRIAGE_MODEL} (triage)\n"
        f"  Pass 2: {settings.CLAUDE_MODEL} (refinement on transitions)"
    )

    # ── Pass 1: Cheap triage with Haiku ──
    triage_results = classify_frames_with_claude(
        frames,
        context_hint=context_hint,
        job_id=job_id,
        progress_phase="triage",
        progress_label="Pass 1: Quick triage classification",
        model=settings.CLAUDE_TRIAGE_MODEL,
    )

    if not triage_results:
        return []

    # ── Identify transition zones ──
    # A "transition zone" is any frame where the state changes from its
    # predecessor, plus 1 frame of padding on each side. Also include all
    # result states and low-confidence frames regardless.
    sorted_results = sorted(triage_results, key=lambda r: r.get("timestamp", 0))
    transition_indices = set()

    for i in range(len(sorted_results)):
        r = sorted_results[i]

        # Always re-check result states and rank screens (critical for accuracy)
        if r.get("state") in RESULT_STATES or r.get("state") == RANK_SUMMARY_STATE:
            transition_indices.add(i)
            continue

        # Always re-check low confidence and frames whose triage batch failed
        if r.get("confidence") in ("low", "parse_error"):
            transition_indices.add(i)
            continue

        # State change from previous frame
        if i > 0 and r.get("state") != sorted_results[i - 1].get("state"):
            transition_indices.add(i - 1)  # frame before transition
            transition_indices.add(i)       # transition frame
            if i + 1 < len(sorted_results):
                transition_indices.add(i + 1)  # frame after transition

    # Build the refinement frame list
    refine_frames = []
    frame_by_ts = {f[1]: f for f in frames}  # timestamp -> (idx, ts, path)
    for i in sorted(transition_indices):
        ts = sorted_results[i].get("timestamp")
        if ts is not None and ts in frame_by_ts:
            refine_frames.append(frame_by_ts[ts])

    if not refine_frames:
        logger.info("Two-pass: no transition zones found, using triage results")
        return triage_results

    savings_pct = (1 - len(refine_frames) / len(frames)) * 100
    logger.info(
        f"Two-pass: {len(refine_frames)}/{len(frames)} frames need refinement "
        f"({savings_pct:.0f}% savings from triage pass)"
    )

    # ── Pass 2: Accurate refinement with Sonnet ──
    refined_results = classify_frames_with_claude(
        refine_frames,
        context_hint=context_hint,
        job_id=job_id,
        progress_phase="refining_classification",
        progress_label="Pass 2: Refining transition zones",
    )

    # Merge: replace triage results with refined results where available
    refined_by_ts = {r["timestamp"]: r for r in refined_results}
    final_results = []
    for r in sorted_results:
        ts = r.get("timestamp")
        if ts in refined_by_ts:
            final_results.append(refined_by_ts[ts])
        else:
            final_results.append(r)

    logger.info(f"Two-pass classification complete: {len(final_results)} frames")
    return final_results
