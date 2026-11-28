"""Rate limiting utilities.

Provides a `limiter` instance for applying per-endpoint rate limits
in server mode. In desktop mode (single-user local app), rate limiting
is skipped entirely.

Usage in route modules:

    from app.rate_limit import limiter
    from fastapi import Request

    @router.post("/expensive-operation")
    @limiter.limit("5/minute")
    async def expensive_operation(request: Request):
        ...

The `@limiter.limit()` decorator is a no-op when `limiter` is the
_NoOpLimiter (desktop mode or slowapi not installed).
"""

import logging
from app.config import settings

logger = logging.getLogger(__name__)


class _NoOpLimiter:
    """Drop-in replacement for Limiter when rate limiting is disabled.

    All method calls are silently ignored so route decorators don't need
    conditional logic.
    """

    def limit(self, *args, **kwargs):
        """Return a no-op decorator."""
        def decorator(func):
            return func
        return decorator

    def shared_limit(self, *args, **kwargs):
        def decorator(func):
            return func
        return decorator


limiter = _NoOpLimiter()

if not settings.is_desktop:
    try:
        from slowapi import Limiter
        from slowapi.util import get_remote_address

        limiter = Limiter(
            key_func=get_remote_address,
            default_limits=["120/minute"],
        )
        logger.info("Rate limiter initialized: 120 req/min default")
    except ImportError:
        logger.warning("slowapi not installed — rate limiting disabled")
