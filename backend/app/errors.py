"""Error handling utilities for HTTP responses."""

from app.config import settings


def safe_error_detail(exc: Exception, fallback: str = "Internal server error") -> str:
    """Return error detail suitable for HTTP responses.

    In desktop mode or debug mode, include the raw exception message
    (the user is also the operator). In server/production mode, return
    a generic message to avoid leaking internal details.
    """
    if settings.is_desktop or settings.DEBUG:
        return f"{fallback}: {str(exc)}"
    return fallback
