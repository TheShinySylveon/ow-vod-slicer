"""Local filesystem storage service for desktop mode.

Drop-in replacement for S3StorageService that stores files on the local filesystem.
All methods match the S3StorageService interface so the rest of the app doesn't
need to know which backend is being used.
"""

import hashlib
import logging
import os
import shutil
import time
import uuid
from pathlib import Path
from typing import BinaryIO, Optional

from app.config import settings
from app.services.storage_factory import StorageException

logger = logging.getLogger(__name__)

MAX_PART_NUMBER = 10000


def safe_storage_path(storage_root: Path, key: str) -> Path:
    """Resolve a storage key to a path inside storage_root, or raise.

    Keys are server-generated ("vods/<uuid>.mp4"), so anything that looks
    like a Windows path (backslashes, drive letters, UNC network shares)
    is rejected *before* touching the filesystem: resolving a UNC path would
    make Windows connect to that host and leak the user's NTLM credentials.
    """
    if not key or "\\" in key or ":" in key or "\x00" in key:
        raise StorageException(f"Invalid storage key: {key}")
    root = storage_root.resolve()
    path = (root / key.lstrip("/")).resolve()
    if path == root or not path.is_relative_to(root):
        raise StorageException(f"Invalid storage key: {key}")
    return path


def _canonical_upload_id(upload_id: str) -> str:
    """Upload IDs are UUIDs we generate; reject anything else (e.g. paths)."""
    try:
        canonical = str(uuid.UUID(str(upload_id)))
    except (ValueError, AttributeError, TypeError):
        raise StorageException("Invalid upload ID")
    if canonical != str(upload_id).lower():
        raise StorageException("Invalid upload ID")
    return canonical


class LocalStorageService:
    """Service for managing file storage on the local filesystem.

    Files are stored under STORAGE_DIR with the same key structure as S3.
    Presigned URLs are replaced with local file:// URLs served via the
    FastAPI static file endpoint.
    """

    def __init__(self):
        """Initialize local storage directory."""
        self.storage_dir = Path(settings.STORAGE_DIR)
        self.storage_dir.mkdir(parents=True, exist_ok=True)

        # Base URL for serving files (set by the running backend)
        self.base_url = f"http://127.0.0.1:{settings.BACKEND_PORT}/api/storage"

        logger.info(f"Local storage initialized: {self.storage_dir}")

    def _key_to_path(self, key: str) -> Path:
        """Convert an S3-style key to a local file path."""
        return safe_storage_path(self.storage_dir, key)

    def _parts_dir(self, upload_id: str) -> Path:
        """Directory holding the parts of a multipart upload (validated ID)."""
        return self.storage_dir / ".multipart" / _canonical_upload_id(upload_id)

    def upload_file(
        self,
        file_obj: BinaryIO,
        key: str,
        content_type: str = "application/octet-stream",
    ) -> str:
        """Upload a file from file object to local storage.

        Args:
            file_obj: File-like object to upload
            key: Storage key (path relative to storage root)
            content_type: MIME type (stored as metadata but not enforced)

        Returns:
            Storage key of uploaded file
        """
        try:
            dest = self._key_to_path(key)
            dest.parent.mkdir(parents=True, exist_ok=True)

            logger.info(f"Storing file locally: {key} ({content_type})")

            with open(dest, "wb") as f:
                # Read in chunks to handle large files
                while True:
                    chunk = file_obj.read(8 * 1024 * 1024)  # 8MB chunks
                    if not chunk:
                        break
                    f.write(chunk)

            logger.info(f"Successfully stored {key} ({dest.stat().st_size} bytes)")
            return key

        except Exception as e:
            logger.error(f"Failed to store {key}: {e}")
            raise StorageException(f"Upload failed: {e}")

    def upload_file_path(
        self,
        file_path: str,
        key: str,
        content_type: str = "application/octet-stream",
    ) -> str:
        """Upload a file from local path to storage.

        Args:
            file_path: Source file path
            key: Storage key
            content_type: MIME type

        Returns:
            Storage key of uploaded file
        """
        try:
            dest = self._key_to_path(key)
            dest.parent.mkdir(parents=True, exist_ok=True)

            logger.info(f"Copying file to storage: {file_path} -> {key}")

            shutil.copy2(file_path, dest)

            logger.info(f"Successfully stored {key}")
            return key

        except Exception as e:
            logger.error(f"Failed to store {key}: {e}")
            raise StorageException(f"Upload failed: {e}")

    def download_file(self, key: str, file_path: str) -> None:
        """Download (copy) a file from storage to local path.

        Args:
            key: Storage key
            file_path: Destination file path
        """
        try:
            src = self._key_to_path(key)
            if not src.exists():
                raise StorageException(f"File not found: {key}")

            logger.info(f"Copying from storage: {key} -> {file_path}")

            Path(file_path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, file_path)

            logger.info(f"Successfully copied {key} to {file_path}")

        except StorageException:
            raise
        except Exception as e:
            logger.error(f"Failed to download {key}: {e}")
            raise StorageException(f"Download failed: {e}")

    def file_exists(self, key: str) -> bool:
        """Check if a file exists in storage."""
        return self._key_to_path(key).exists()

    # ── Multipart upload emulation ────────────────────────────────────
    # Desktop mode doesn't need real multipart uploads, but we implement
    # the interface so the upload API works unchanged.

    def create_multipart_upload(
        self, key: str, content_type: str = "application/octet-stream"
    ) -> str:
        """Start a multipart upload. Returns an upload ID."""
        upload_id = str(uuid.uuid4())
        parts_dir = self.storage_dir / ".multipart" / upload_id
        parts_dir.mkdir(parents=True, exist_ok=True)

        # Store metadata
        meta_file = parts_dir / "_meta.txt"
        meta_file.write_text(f"{key}\n{content_type}")

        logger.info(f"Created multipart upload {upload_id} for {key}")
        return upload_id

    def generate_presigned_part_urls(
        self,
        key: str,
        upload_id: str,
        num_parts: int,
        expires_in: int = 7200,
    ) -> list:
        """Generate URLs for each part of a multipart upload.

        In desktop mode, these point to the local backend's upload endpoint.
        """
        urls = []
        for part_num in range(1, num_parts + 1):
            url = f"{self.base_url}/multipart/{upload_id}/part/{part_num}"
            urls.append({"part_number": part_num, "url": url})
        logger.info(f"Generated {num_parts} part URLs for {key}")
        return urls

    def complete_multipart_upload(
        self, key: str, upload_id: str, parts: list
    ) -> None:
        """Finish a multipart upload by concatenating all parts."""
        try:
            parts_dir = self._parts_dir(upload_id)
            if not parts_dir.is_dir():
                raise StorageException(f"Unknown upload ID: {upload_id}")
            dest = self._key_to_path(key)
            dest.parent.mkdir(parents=True, exist_ok=True)

            sorted_parts = sorted(parts, key=lambda x: x["part_number"])

            with open(dest, "wb") as out:
                for part in sorted_parts:
                    part_number = int(part["part_number"])
                    if not 1 <= part_number <= MAX_PART_NUMBER:
                        raise StorageException(f"Invalid part number: {part_number}")
                    part_file = parts_dir / f"part_{part_number}"
                    if part_file.exists():
                        with open(part_file, "rb") as pf:
                            shutil.copyfileobj(pf, out)

            # Clean up parts
            shutil.rmtree(parts_dir, ignore_errors=True)
            logger.info(f"Completed multipart upload for {key}")

        except Exception as e:
            logger.error(f"Failed to complete multipart upload: {e}")
            raise StorageException(f"Complete multipart upload failed: {e}")

    def abort_multipart_upload(self, key: str, upload_id: str) -> None:
        """Abort a multipart upload (cleanup)."""
        parts_dir = self._parts_dir(upload_id)
        shutil.rmtree(parts_dir, ignore_errors=True)
        logger.info(f"Aborted multipart upload {upload_id}")

    def generate_presigned_url(
        self,
        key: str,
        expires_in: int = 3600,
    ) -> str:
        """Generate a URL for downloading a file.

        In desktop mode, this returns a URL to the local backend's
        file serving endpoint.
        """
        try:
            if not self._key_to_path(key).exists():
                logger.warning(f"Generating URL for non-existent file: {key}")

            # URL-encode the key for safe transport
            import urllib.parse
            encoded_key = urllib.parse.quote(key, safe="")

            url = f"{self.base_url}/files/{encoded_key}"
            logger.debug(f"Generated local URL for {key}")
            return url

        except Exception as e:
            logger.error(f"Failed to generate URL for {key}: {e}")
            raise StorageException(f"URL generation error: {e}")

    def delete_file(self, key: str) -> None:
        """Delete a file from storage."""
        try:
            path = self._key_to_path(key)
            if path.exists():
                path.unlink()
                logger.info(f"Deleted {key}")
            else:
                logger.warning(f"File not found for deletion: {key}")

        except Exception as e:
            logger.error(f"Failed to delete {key}: {e}")
            raise StorageException(f"Deletion failed: {e}")

    def list_files(self, prefix: str = "") -> list:
        """List files in storage with optional prefix."""
        try:
            if prefix:
                search_dir = self._key_to_path(prefix)
            else:
                search_dir = self.storage_dir

            if not search_dir.exists():
                return []

            keys = []
            for path in search_dir.rglob("*"):
                if path.is_file() and ".multipart" not in str(path):
                    rel = path.relative_to(self.storage_dir)
                    keys.append(str(rel).replace("\\", "/"))

            logger.info(f"Found {len(keys)} files with prefix: {prefix or '(none)'}")
            return keys

        except Exception as e:
            logger.error(f"Failed to list files: {e}")
            raise StorageException(f"List files failed: {e}")

    def get_file_size(self, key: str) -> int:
        """Get file size in bytes."""
        path = self._key_to_path(key)
        if not path.exists():
            raise StorageException(f"File not found: {key}")
        return path.stat().st_size

    def get_file_metadata(self, key: str) -> dict:
        """Get file metadata."""
        path = self._key_to_path(key)
        if not path.exists():
            raise StorageException(f"File not found: {key}")

        import mimetypes
        stat = path.stat()
        content_type = mimetypes.guess_type(str(path))[0] or "application/octet-stream"

        return {
            "size": stat.st_size,
            "content_type": content_type,
            "last_modified": time.strftime(
                "%Y-%m-%dT%H:%M:%SZ", time.gmtime(stat.st_mtime)
            ),
        }

    # ── Helper: save a multipart chunk ────────────────────────────────

    def save_multipart_part(
        self, upload_id: str, part_number: int, data: bytes
    ) -> str:
        """Save a single part of a multipart upload. Returns an ETag."""
        parts_dir = self._parts_dir(upload_id)
        if not parts_dir.is_dir():
            raise StorageException(f"Unknown upload ID: {upload_id}")
        if not 1 <= int(part_number) <= MAX_PART_NUMBER:
            raise StorageException(f"Invalid part number: {part_number}")
        part_file = parts_dir / f"part_{int(part_number)}"
        part_file.write_bytes(data)

        # Generate a simple ETag (MD5 hash)
        etag = hashlib.md5(data).hexdigest()
        logger.debug(f"Saved part {part_number} for upload {upload_id} ({len(data)} bytes)")
        return etag

    def cleanup_orphaned_multipart_uploads(self, max_age_hours: int = 24) -> int:
        """Remove .multipart directories older than max_age_hours.

        In desktop mode, orphaned multipart uploads are stored as
        directories under .multipart/. This cleans up ones that were
        never completed or aborted.

        Args:
            max_age_hours: Remove uploads older than this many hours

        Returns:
            Number of uploads cleaned up
        """
        import time as _time

        cutoff_ts = _time.time() - (max_age_hours * 3600)
        multipart_dir = self.storage_dir / ".multipart"
        aborted = 0

        if not multipart_dir.exists():
            return 0

        for upload_dir in multipart_dir.iterdir():
            if not upload_dir.is_dir():
                continue
            try:
                # Use directory modification time as creation proxy
                if upload_dir.stat().st_mtime < cutoff_ts:
                    shutil.rmtree(upload_dir, ignore_errors=True)
                    logger.info(f"Cleaned up orphaned multipart upload: {upload_dir.name}")
                    aborted += 1
            except Exception as e:
                logger.warning(f"Failed to clean up {upload_dir.name}: {e}")

        if aborted:
            logger.info(f"Cleaned up {aborted} orphaned local multipart uploads")
        return aborted

    def get_local_path(self, key: str) -> str:
        """Get the actual filesystem path for a storage key.

        This is a desktop-mode-only convenience for when the backend
        needs direct file access (e.g., ffmpeg processing).
        """
        return str(self._key_to_path(key))
