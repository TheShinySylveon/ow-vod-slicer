"""Transparent encryption for sensitive values stored in app_settings.

Uses Fernet (AES-128-CBC + HMAC-SHA256) with a key derived from:
  1. SECRET_KEY env var (if set -- recommended for server deployments), or
  2. Machine identity (hostname + MAC address) as a fallback for desktop mode.

This provides defense-in-depth: if the database file is exfiltrated, the
secrets aren't immediately readable. It does NOT protect against an
attacker with full access to the running machine (they could derive the
same key). For production server deployments, always set SECRET_KEY.

Encrypted values are prefixed with "enc:" so we can distinguish them
from legacy plaintext values and migrate transparently.
"""

import base64
import hashlib
import logging
import os
import uuid
from typing import Optional

logger = logging.getLogger(__name__)

_ENC_PREFIX = "enc:"
_fernet = None


def _get_fernet():
    """Lazily initialize and cache the Fernet instance."""
    global _fernet
    if _fernet is not None:
        return _fernet

    try:
        from cryptography.fernet import Fernet

        secret = os.environ.get("SECRET_KEY", "")
        if not secret:
            # Derive from machine identity (desktop fallback)
            machine_id = f"{os.name}-{uuid.getnode()}"
            secret = machine_id

        # Fernet requires a 32-byte URL-safe base64-encoded key
        key_bytes = hashlib.sha256(secret.encode()).digest()
        fernet_key = base64.urlsafe_b64encode(key_bytes)
        _fernet = Fernet(fernet_key)
        return _fernet

    except ImportError:
        logger.warning("cryptography not installed -- secrets stored in plaintext")
        return None


def encrypt_value(plaintext: str) -> str:
    """Encrypt a string value. Returns prefixed ciphertext or plaintext on failure."""
    fernet = _get_fernet()
    if fernet is None:
        return plaintext
    try:
        token = fernet.encrypt(plaintext.encode("utf-8"))
        return _ENC_PREFIX + token.decode("ascii")
    except Exception as e:
        logger.warning(f"Encryption failed, storing plaintext: {e}")
        return plaintext


def decrypt_value(stored: str) -> str:
    """Decrypt a stored value. Handles both encrypted and legacy plaintext."""
    if not stored.startswith(_ENC_PREFIX):
        # Legacy plaintext -- return as-is
        return stored

    fernet = _get_fernet()
    if fernet is None:
        logger.warning("Cannot decrypt: cryptography not installed")
        return stored  # Return raw (unusable but safe)

    try:
        token = stored[len(_ENC_PREFIX):].encode("ascii")
        return fernet.decrypt(token).decode("utf-8")
    except Exception as e:
        logger.warning(f"Decryption failed (key may have changed): {e}")
        return stored  # Return raw -- caller should handle gracefully
