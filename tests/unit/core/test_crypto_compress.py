import pytest

from neuroca.core.utils.crypto_compress import (
    _compress_data,
    _decompress_data,
    _encrypt_data,
)
from neuroca.core.utils.serialization import (
    CompressionMethod,
    SecurityError,
    _decrypt_data,
)


def test_compress_none_roundtrip():
    payload = b"abc" * 100
    out = _compress_data(payload, CompressionMethod.NONE)
    assert out == payload
    rin = _decompress_data(out, CompressionMethod.NONE)
    assert rin == payload


def test_compress_gzip_roundtrip():
    payload = b"A" * 4096
    out = _compress_data(payload, CompressionMethod.GZIP)
    assert out != payload  # should actually compress
    rin = _decompress_data(out, CompressionMethod.GZIP)
    assert rin == payload


def test_compress_zlib_roundtrip():
    payload = b"B" * 4096
    out = _compress_data(payload, CompressionMethod.ZLIB)
    assert out != payload  # should actually compress
    rin = _decompress_data(out, CompressionMethod.ZLIB)
    assert rin == payload


def test_encrypt_decrypt_roundtrip():
    payload = b"secret-data"
    package = _encrypt_data(payload, "passw0rd")
    recovered = _decrypt_data(package, "passw0rd")
    assert recovered == payload


def test_encrypt_decrypt_bad_password_raises():
    payload = b"secret"
    package = _encrypt_data(payload, "correct")
    with pytest.raises(SecurityError):
        _ = _decrypt_data(package, "wrong")


def test_encrypt_package_contains_salt_and_method():
    payload = b"data"
    package = _encrypt_data(payload, "pw")
    assert isinstance(package.get("salt"), (bytes, bytearray))
    assert package.get("method") == b"fernet"
    assert len(package.get("salt")) >= 16


def test_compress_invalid_method_raises():
    payload = b"x" * 100
    with pytest.raises(ValueError):
        _ = _compress_data(payload, "brotli")  # unsupported method
    with pytest.raises(ValueError):
        _ = _decompress_data(payload, "brotli")  # unsupported method