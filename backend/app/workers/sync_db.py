"""Synchronous database session for Celery workers and desktop task runner.

Celery workers run in a separate process and cannot use async sessions.
The desktop task runner uses threads — also needs synchronous access.
This module provides synchronous SQLAlchemy sessions with proper connection pooling.
"""

import logging
from contextlib import contextmanager
from typing import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker, Session

from app.config import settings
from app.models import Base

logger = logging.getLogger(__name__)


def _convert_async_url_to_sync(async_url: str) -> str:
    """Convert an async database URL to its synchronous equivalent."""
    if async_url.startswith("postgresql+asyncpg://"):
        return async_url.replace("postgresql+asyncpg://", "postgresql+psycopg2://")
    elif async_url.startswith("sqlite+aiosqlite://"):
        # Replace driver prefix only — the slashes after :// are already correct.
        # sqlite+aiosqlite:///C:/Users/... → sqlite:///C:/Users/... (3 slashes)
        # Adding an extra slash would produce sqlite:////C: which is invalid.
        return async_url.replace("sqlite+aiosqlite://", "sqlite://")
    elif async_url.startswith("postgresql://"):
        return async_url
    elif async_url.startswith("sqlite:///"):
        return async_url
    else:
        raise ValueError(f"Unsupported database URL: {async_url}")


# Create sync engine with connection pooling
sync_database_url = _convert_async_url_to_sync(settings.DATABASE_URL)

_engine_kwargs = dict(
    echo=settings.DEBUG,
    future=True,
)

if settings.is_sqlite:
    _engine_kwargs["connect_args"] = {
        "check_same_thread": False,
        "timeout": 30,  # Wait up to 30s for SQLite locks (default is 5s)
    }
else:
    _engine_kwargs.update(
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=5,
        pool_recycle=3600,
    )

sync_engine = create_engine(sync_database_url, **_engine_kwargs)

# Apply SQLite PRAGMAs on every sync connection (mirrors database.py async engine).
# WAL mode is database-level (set once, persists), but busy_timeout is per-connection.
if settings.is_sqlite:
    @event.listens_for(sync_engine, "connect")
    def _set_sqlite_pragma(dbapi_conn, connection_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.close()

# Create session factory
SyncSessionLocal = sessionmaker(
    bind=sync_engine,
    class_=Session,
    expire_on_commit=False,
    autoflush=False,
)


@contextmanager
def get_sync_db() -> Generator[Session, None, None]:
    """Get a synchronous database session with proper cleanup.

    Usage:
        with get_sync_db() as session:
            # Use session
            result = session.execute(...)
            session.commit()

    Yields:
        SQLAlchemy synchronous session
    """
    session = SyncSessionLocal()
    try:
        yield session
    except Exception as e:
        logger.error(f"Database error: {str(e)}", exc_info=True)
        session.rollback()
        raise
    finally:
        session.close()


def get_sync_session() -> Session:
    """Create a synchronous database session.

    Returns:
        SQLAlchemy synchronous session

    Note: Caller is responsible for closing the session.
    """
    return SyncSessionLocal()
