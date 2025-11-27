"""
Crypto and compression helpers for Neuroca.

These helpers were extracted from serialization.py to reduce file size
and improve modularity per the 500-LOC architecture rule.
"""

from __future__ import annotations

import gzip
import os
import zlib
from typing import Optional, Any

from cryptography.fernet import Fernet
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC


def _get_encryption_key(password: str, salt: Optional[bytes] = None) -> tuple[bytes, bytes]:
    """
    Generate an encryption key from a password using PBKDF2 (SHA256).
    """
    if salt is None:
        salt = os.urandom(16)

    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=100000,
        backend=default_backend(),
    )
    key = Fernet.generate_key()
    # The generated Fernet key has appropriate formatting; however, to follow
    # the original derivation semantics we encode the derived key to urlsafe b64.
    # We will mirror original behavior to keep compatibility:
    #
    # Note: The original code produced a urlsafe_b64 of the derived bytes, which
    # Fernet accepts. We reproduce that here.
    derived_key = kdf.derive(password.encode())
    from base64 import urlsafe_b64encode

    return urlsafe_b64encode(derived_key), salt


def _encrypt_data(data: bytes, password: str) -> dict[str, bytes]:
    """
    Encrypt bytes using Fernet symmetric encryption with a PBKDF2-derived key.
    """
    key, salt = _get_encryption_key(password)
    fernet = Fernet(key)
    encrypted_data = fernet.encrypt(data)

    return {
        "data": encrypted_data,
        "salt": salt,
        "method": b"fernet",
    }


def _compress_data(data: bytes, method: Any) -> bytes:
    """
    Compress data using the specified method (CompressionMethod).
    The caller provides the enum to avoid import cycles.
    """
    # method is expected to be an enum with values: NONE, GZIP, ZLIB
    name = getattr(method, "name", str(method)).lower()
    if name == "none":
        return data
    if name == "gzip":
        return gzip.compress(data)
    if name == "zlib":
        return zlib.compress(data)
    raise ValueError(f"Unsupported compression method: {method}")


def _decompress_data(data: bytes, method: Any) -> bytes:
    """
    Decompress data using the specified method (CompressionMethod).
    The caller provides the enum to avoid import cycles.
    """
    name = getattr(method, "name", str(method)).lower()
    if name == "none":
        return data
    if name == "gzip":
        return gzip.decompress(data)
    if name == "zlib":
        return zlib.decompress(data)
    raise ValueError(f"Unsupported decompression method: {method}")


__all__ = [
    "_get_encryption_key",
    "_encrypt_data",
    "_compress_data",
    "_decompress_data",
]