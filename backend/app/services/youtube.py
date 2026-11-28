"""YouTube upload service using Google OAuth2 + YouTube Data API v3.

Handles:
  - OAuth2 authorization flow (consent URL, token exchange, refresh)
  - Token storage in the app_settings DB table
  - Video upload via resumable media upload

Credentials can be configured via:
  1. The in-app Settings page (stored in DB → app_settings table)
  2. Environment variables (GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET) as fallback
"""

import json
import logging
import tempfile
from pathlib import Path
from typing import Optional, Tuple

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from app.config import settings

logger = logging.getLogger(__name__)

# YouTube API scopes needed for upload
YOUTUBE_SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

# Keys used in the app_settings table
TOKEN_KEY = "youtube_oauth_token"
CREDENTIALS_KEY = "youtube_credentials"  # client_id + client_secret from setup wizard


def _load_db_credentials_sync() -> Optional[dict]:
    """Load YouTube API credentials from DB (sync, for Celery workers)."""
    try:
        from app.workers.sync_db import get_sync_db
        from app.models import AppSetting
        from app.services.crypto import decrypt_value
        with get_sync_db() as session:
            setting = session.query(AppSetting).filter(AppSetting.key == CREDENTIALS_KEY).first()
            if setting:
                return json.loads(decrypt_value(setting.value))
    except Exception:
        pass
    return None


def get_youtube_credentials() -> Tuple[str, str, str]:
    """Get YouTube client_id, client_secret, redirect_uri.

    Checks the DB first (set via setup wizard), falls back to env vars.
    Returns (client_id, client_secret, redirect_uri).
    """
    # Try DB first
    db_creds = _load_db_credentials_sync()
    if db_creds and db_creds.get("client_id") and db_creds.get("client_secret"):
        return (
            db_creds["client_id"],
            db_creds["client_secret"],
            db_creds.get("redirect_uri", settings.GOOGLE_REDIRECT_URI),
        )

    # Fall back to env vars
    return (
        settings.GOOGLE_CLIENT_ID,
        settings.GOOGLE_CLIENT_SECRET,
        settings.GOOGLE_REDIRECT_URI,
    )


def _get_client_config() -> dict:
    """Build the Google OAuth client config dict."""
    client_id, client_secret, redirect_uri = get_youtube_credentials()
    return {
        "web": {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [redirect_uri],
        }
    }


def get_authorization_url() -> Tuple[str, str]:
    """Generate the Google OAuth consent URL with CSRF state token.

    Returns:
        Tuple of (auth_url, state) — the caller must store `state` and
        verify it in the callback to prevent CSRF attacks.
    """
    flow = Flow.from_client_config(
        _get_client_config(),
        scopes=YOUTUBE_SCOPES,
        redirect_uri=settings.GOOGLE_REDIRECT_URI,
    )
    auth_url, state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",  # Always show consent to get refresh_token
    )
    return auth_url, state


def exchange_code_for_token(authorization_code: str) -> dict:
    """Exchange the OAuth authorization code for access + refresh tokens.

    Returns the token dict (access_token, refresh_token, expiry, etc).
    """
    flow = Flow.from_client_config(
        _get_client_config(),
        scopes=YOUTUBE_SCOPES,
        redirect_uri=settings.GOOGLE_REDIRECT_URI,
    )
    flow.fetch_token(code=authorization_code)
    creds = flow.credentials

    token_data = {
        "token": creds.token,
        "refresh_token": creds.refresh_token,
        "token_uri": creds.token_uri,
        "client_id": creds.client_id,
        "client_secret": creds.client_secret,
        "scopes": list(creds.scopes or YOUTUBE_SCOPES),
    }
    if creds.expiry:
        token_data["expiry"] = creds.expiry.isoformat()

    return token_data


def _build_credentials(token_data: dict) -> Credentials:
    """Build a google Credentials object from stored token data."""
    client_id, client_secret, _ = get_youtube_credentials()
    return Credentials(
        token=token_data.get("token"),
        refresh_token=token_data.get("refresh_token"),
        token_uri=token_data.get("token_uri", "https://oauth2.googleapis.com/token"),
        client_id=token_data.get("client_id", client_id),
        client_secret=token_data.get("client_secret", client_secret),
        scopes=token_data.get("scopes", YOUTUBE_SCOPES),
    )


def upload_video(
    token_data: dict,
    video_path: str,
    title: str,
    description: str = "",
    tags: Optional[list] = None,
    privacy: Optional[str] = None,
    category_id: str = "20",  # Gaming category
) -> Tuple[str, str]:
    """Upload a video to YouTube.

    Args:
        token_data: OAuth token dict (from app_settings)
        video_path: Path to the video file on disk
        title: YouTube video title
        description: YouTube video description
        tags: List of tags
        privacy: "unlisted", "private", or "public"
        category_id: YouTube category (20 = Gaming)

    Returns:
        Tuple of (video_id, video_url)

    Raises:
        Exception on upload failure
    """
    if privacy is None:
        privacy = settings.YOUTUBE_DEFAULT_PRIVACY

    creds = _build_credentials(token_data)
    youtube = build("youtube", "v3", credentials=creds)

    body = {
        "snippet": {
            "title": title[:100],  # YouTube limit
            "description": description[:5000],
            "tags": (tags or [])[:500],
            "categoryId": category_id,
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        },
    }

    media = MediaFileUpload(
        video_path,
        mimetype="video/mp4",
        resumable=True,
        chunksize=10 * 1024 * 1024,  # 10MB chunks
    )

    request = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=media,
    )

    logger.info(f"Starting YouTube upload: {title}")

    response = None
    while response is None:
        status, response = request.next_chunk(num_retries=5)
        if status:
            pct = int(status.progress() * 100)
            logger.info(f"YouTube upload progress: {pct}%")

    video_id = response["id"]
    video_url = f"https://www.youtube.com/watch?v={video_id}"

    # If the credentials were refreshed during the upload (expired access token),
    # propagate the new token back into token_data so the caller can persist it.
    if creds.token != token_data.get("token"):
        token_data["token"] = creds.token
        if creds.expiry:
            token_data["expiry"] = creds.expiry.isoformat()
        logger.info("OAuth token was refreshed during upload — token_data updated")

    logger.info(f"YouTube upload complete: {video_url}")
    return video_id, video_url


async def check_auth_configured_async(db) -> bool:
    """Async version: Check if Google OAuth credentials are configured.

    Checks DB first (from setup wizard), then falls back to env vars.
    Used by API endpoints that have an async DB session.
    """
    from app.models import AppSetting
    from sqlalchemy import select

    result = await db.execute(
        select(AppSetting).where(AppSetting.key == CREDENTIALS_KEY)
    )
    db_creds = result.scalars().first()
    if db_creds:
        import json
        from app.services.crypto import decrypt_value
        data = json.loads(decrypt_value(db_creds.value))
        if data.get("client_id") and data.get("client_secret"):
            return True

    return bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET)


def check_auth_configured() -> bool:
    """Check if Google OAuth credentials are configured (DB or env)."""
    client_id, client_secret, _ = get_youtube_credentials()
    return bool(client_id and client_secret)
