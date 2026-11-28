"""HTTP Basic Auth middleware for API protection.

Provides optional Basic Auth authentication for all API routes.
Auth is only enforced if AUTH_USERNAME is configured in settings.
"""

import hmac
import logging
from fastapi import HTTPException, Depends
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from typing import Optional

from app.config import settings

logger = logging.getLogger(__name__)

security = HTTPBasic(auto_error=False)


async def verify_auth(
    credentials: Optional[HTTPBasicCredentials] = Depends(security),
) -> Optional[str]:
    """Verify HTTP Basic Auth credentials.

    If AUTH_USERNAME is not configured, auth is skipped (dev mode).
    If AUTH_USERNAME is configured, valid credentials are required.

    Args:
        credentials: HTTP Basic Auth credentials from request

    Returns:
        Username if authenticated, None if auth not required

    Raises:
        HTTPException: If credentials are invalid and auth is required
    """
    # If auth not configured, skip
    if not settings.AUTH_USERNAME:
        return None

    # Auth is required
    if not credentials:
        logger.warning("Missing Basic Auth credentials")
        raise HTTPException(
            status_code=401,
            detail="Missing authentication credentials",
            headers={"WWW-Authenticate": "Basic"},
        )

    # Verify username and password (constant-time comparison to prevent timing attacks)
    username_match = hmac.compare_digest(credentials.username, settings.AUTH_USERNAME)
    password_match = hmac.compare_digest(credentials.password, settings.AUTH_PASSWORD)

    if not (username_match and password_match):
        logger.warning(f"Invalid auth attempt for user: {credentials.username}")
        raise HTTPException(
            status_code=401,
            detail="Invalid authentication credentials",
            headers={"WWW-Authenticate": "Basic"},
        )

    logger.debug(f"Authenticated user: {credentials.username}")
    return credentials.username
