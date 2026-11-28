"""Storage service factory.

Returns the appropriate storage backend based on DESKTOP_MODE:
  - Desktop mode: LocalStorageService (local filesystem)
  - Server mode: S3StorageService (S3/MinIO/DigitalOcean Spaces)

Usage:
    from app.services.storage_factory import get_storage, StorageException
    storage = get_storage()
    storage.upload_file(...)
"""

import threading

from app.config import settings


class StorageException(Exception):
    """Base exception for storage operations."""
    pass

_instance = None
_lock = threading.Lock()


def get_storage():
    """Get the storage service singleton.

    Returns LocalStorageService in desktop mode, S3StorageService otherwise.
    Thread-safe: uses a lock to prevent duplicate instance creation in
    desktop mode's ThreadPoolExecutor.
    """
    global _instance

    if _instance is not None:
        return _instance

    with _lock:
        # Double-checked locking: re-check after acquiring lock
        if _instance is not None:
            return _instance

        if settings.is_desktop:
            from app.services.local_storage import LocalStorageService
            _instance = LocalStorageService()
        else:
            from app.services.storage import S3StorageService
            _instance = S3StorageService()

    return _instance


def reset_storage():
    """Reset the storage singleton (for testing)."""
    global _instance
    _instance = None
