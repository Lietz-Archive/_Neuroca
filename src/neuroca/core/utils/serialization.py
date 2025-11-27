"""
Serialization Utilities for NeuroCognitive Architecture

This module provides comprehensive serialization and deserialization utilities for the NCA system.
It supports various data formats (JSON, Pickle, MessagePack, etc.) with configurable options
for security, compression, and versioning.

The module implements:
1. Safe serialization/deserialization with proper error handling
2. Format conversion utilities
3. Custom serializers for complex NCA-specific objects
4. Versioned serialization for backward compatibility
5. Compression options for efficient storage and transmission

Usage Examples:
    # Basic JSON serialization
    data = {"key": "value", "nested": {"data": [1, 2, 3]}}
    serialized = serialize(data)
    deserialized = deserialize(serialized)
    
    # Serializing with specific format and compression
    serialized = serialize(complex_object, format="pickle", compress=True)
    
    # Versioned serialization for backward compatibility
    serialized = serialize_versioned(data, version="1.2")
    deserialized = deserialize_versioned(serialized)
"""

import hashlib
import json
import logging
import pickle
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Optional, Union

import msgpack
from cryptography.fernet import Fernet
from neuroca.core.utils.secure_pickle import restricted_pickle_loads as _restricted_pickle_loads
from neuroca.core.utils.json_serialization import (
    NCAJSONEncoder,
    _json_object_hook,
    CUSTOM_SERIALIZERS,
    CUSTOM_DESERIALIZERS,
)
from neuroca.core.utils.crypto_compress import (
    _get_encryption_key,
    _encrypt_data,
    _compress_data,
    _decompress_data,
)

# Configure module logger
logger = logging.getLogger(__name__)


class SerializationFormat(Enum):
    """Supported serialization formats."""
    JSON = "json"
    PICKLE = "pickle"
    MSGPACK = "msgpack"
    CUSTOM = "custom"


class CompressionMethod(Enum):
    """Supported compression methods."""
    NONE = "none"
    GZIP = "gzip"
    ZLIB = "zlib"


class SerializationError(Exception):
    """Base exception for serialization errors."""
    pass


class DeserializationError(Exception):
    """Base exception for deserialization errors."""
    pass


class UnsupportedFormatError(SerializationError):
    """Exception raised when an unsupported format is requested."""
    pass


class VersionMismatchError(DeserializationError):
    """Exception raised when version mismatch occurs during deserialization."""
    pass


class SecurityError(DeserializationError):
    """Exception raised for security-related issues."""
    pass


# moved to neuroca.core.utils.crypto_compress._get_encryption_key


# moved to neuroca.core.utils.crypto_compress._encrypt_data


def _decrypt_data(encrypted_package: dict[str, bytes], password: str) -> bytes:
    """
    Decrypt data using the appropriate method.
    
    Args:
        encrypted_package: Dictionary containing encrypted data and metadata
        password: Password for decryption
        
    Returns:
        Decrypted bytes
    """
    if encrypted_package.get("method") != b"fernet":
        raise SecurityError(f"Unsupported encryption method: {encrypted_package.get('method')}")
    
    key, _ = _get_encryption_key(password, encrypted_package["salt"])
    fernet = Fernet(key)
    
    try:
        return fernet.decrypt(encrypted_package["data"])
    except Exception as e:
        raise SecurityError(f"Decryption failed: {str(e)}")


# moved to neuroca.core.utils.crypto_compress._compress_data


# moved to neuroca.core.utils.crypto_compress._decompress_data


# JSON serialization utilities moved to neuroca.core.utils.json_serialization


# Restricted pickle utilities are provided by neuroca.core.utils.secure_pickle
# imported above as _restricted_pickle_loads

def serialize(
    obj: Any,
    format: Union[str, SerializationFormat] = SerializationFormat.JSON,
    compress: bool = False,
    compression_method: CompressionMethod = CompressionMethod.GZIP,
    encrypt: bool = False,
    password: Optional[str] = None,
    **kwargs
) -> bytes:
    """
    Serialize an object to bytes using the specified format and options.
    
    Args:
        obj: Object to serialize
        format: Serialization format to use
        compress: Whether to compress the serialized data
        compression_method: Method to use for compression
        encrypt: Whether to encrypt the serialized data
        password: Password for encryption (required if encrypt=True)
        **kwargs: Additional format-specific options
        
    Returns:
        Serialized bytes
        
    Raises:
        SerializationError: If serialization fails
        UnsupportedFormatError: If the requested format is not supported
        ValueError: If encryption is requested without a password
    """
    if isinstance(format, str):
        try:
            format = SerializationFormat(format)
        except ValueError:
            raise UnsupportedFormatError(f"Unsupported serialization format: {format}")
    
    if encrypt and not password:
        raise ValueError("Password is required for encryption")
    
    try:
        # Serialize the object to bytes
        if format == SerializationFormat.JSON:
            serialized = json.dumps(obj, cls=NCAJSONEncoder, **kwargs).encode('utf-8')
        elif format == SerializationFormat.PICKLE:
            serialized = pickle.dumps(obj, protocol=pickle.HIGHEST_PROTOCOL, **kwargs)
        elif format == SerializationFormat.MSGPACK:
            serialized = msgpack.packb(obj, use_bin_type=True, **kwargs)
        elif format == SerializationFormat.CUSTOM:
            if not hasattr(obj, "__serialize__") or not callable(obj.__serialize__):
                raise SerializationError("Object does not support custom serialization")
            serialized = obj.__serialize__()
            if not isinstance(serialized, bytes):
                serialized = json.dumps(serialized).encode('utf-8')
        else:
            raise UnsupportedFormatError(f"Unsupported serialization format: {format}")
        
        # Add format information
        metadata = {
            "format": format.value,
            "compressed": compress,
            "encrypted": encrypt,
            "checksum": hashlib.sha256(serialized).hexdigest()
        }
        
        if compress:
            metadata["compression_method"] = compression_method.value
            serialized = _compress_data(serialized, compression_method)
        
        if encrypt:
            encrypted_package = _encrypt_data(serialized, password)
            serialized = msgpack.packb({
                "metadata": metadata,
                "encrypted_data": encrypted_package
            })
        else:
            serialized = msgpack.packb({
                "metadata": metadata,
                "data": serialized
            })
        
        return serialized
    
    except Exception as e:
        logger.error(f"Serialization error: {str(e)}", exc_info=True)
        raise SerializationError(f"Failed to serialize object: {str(e)}") from e


def deserialize(
    data: bytes,
    password: Optional[str] = None,
    safe_mode: bool = True,
    **kwargs
) -> Any:
    """
    Deserialize an object from bytes.
    
    Args:
        data: Serialized bytes
        password: Password for decryption (if data is encrypted)
        safe_mode: If True, restricts certain operations for security
        **kwargs: Additional format-specific options
        
    Returns:
        Deserialized object
        
    Raises:
        DeserializationError: If deserialization fails
        SecurityError: If security checks fail
    """
    try:
        # Unpack the serialized data
        package = msgpack.unpackb(data)
        metadata = package.get("metadata", {})
        
        format_name = metadata.get("format", "json")
        try:
            format = SerializationFormat(format_name)
        except ValueError:
            raise UnsupportedFormatError(f"Unsupported serialization format: {format_name}")
        
        # Handle encrypted data
        if metadata.get("encrypted", False):
            if not password:
                raise SecurityError("Password required for decryption")
            
            encrypted_package = package.get("encrypted_data", {})
            serialized = _decrypt_data(encrypted_package, password)
        else:
            serialized = package.get("data", b"")
        
        # Verify checksum
        if "checksum" in metadata:
            calculated_checksum = hashlib.sha256(serialized).hexdigest()
            if calculated_checksum != metadata["checksum"]:
                raise SecurityError("Data integrity check failed: checksum mismatch")
        
        # Handle compression
        if metadata.get("compressed", False):
            compression_method_name = metadata.get("compression_method", "gzip")
            compression_method = CompressionMethod(compression_method_name)
            serialized = _decompress_data(serialized, compression_method)
        
        # Deserialize based on format
        if format == SerializationFormat.JSON:
            result = json.loads(serialized.decode('utf-8'), object_hook=_json_object_hook, **kwargs)
        elif format == SerializationFormat.PICKLE:
            if safe_mode:
                raise SecurityError("Pickle deserialization not allowed in safe mode")
            # Ensure restricted unpickler raises project-specific SecurityError
            err_cls = kwargs.pop("error_cls", SecurityError)
            result = _restricted_pickle_loads(serialized, error_cls=err_cls, **kwargs)
        elif format == SerializationFormat.MSGPACK:
            result = msgpack.unpackb(serialized, raw=False, **kwargs)
        elif format == SerializationFormat.CUSTOM:
            # Custom deserialization would typically require a registry of deserializers
            # This is a simplified approach
            if "custom_deserializer" in kwargs and callable(kwargs["custom_deserializer"]):
                result = kwargs["custom_deserializer"](serialized)
            else:
                # Fallback to JSON
                result = json.loads(serialized.decode('utf-8'), object_hook=_json_object_hook)
        else:
            raise UnsupportedFormatError(f"Unsupported deserialization format: {format}")
        
        return result
    
    except Exception as e:
        logger.error(f"Deserialization error: {str(e)}", exc_info=True)
        if isinstance(e, (SecurityError, UnsupportedFormatError)):
            raise
        raise DeserializationError(f"Failed to deserialize data: {str(e)}") from e


def serialize_to_file(
    obj: Any,
    filepath: Union[str, Path],
    format: Union[str, SerializationFormat] = SerializationFormat.JSON,
    compress: bool = True,
    encrypt: bool = False,
    password: Optional[str] = None,
    **kwargs
) -> None:
    """
    Serialize an object and save it to a file.
    
    Args:
        obj: Object to serialize
        filepath: Path to save the serialized data
        format: Serialization format to use
        compress: Whether to compress the serialized data
        encrypt: Whether to encrypt the serialized data
        password: Password for encryption (required if encrypt=True)
        **kwargs: Additional format-specific options
        
    Raises:
        SerializationError: If serialization or file writing fails
    """
    try:
        serialized = serialize(
            obj, 
            format=format, 
            compress=compress, 
            encrypt=encrypt, 
            password=password, 
            **kwargs
        )
        
        filepath = Path(filepath)
        filepath.parent.mkdir(parents=True, exist_ok=True)
        
        with open(filepath, 'wb') as f:
            f.write(serialized)
            
        logger.debug(f"Successfully serialized object to {filepath}")
    
    except Exception as e:
        logger.error(f"Failed to serialize to file {filepath}: {str(e)}", exc_info=True)
        raise SerializationError(f"Failed to serialize to file: {str(e)}") from e


def deserialize_from_file(
    filepath: Union[str, Path],
    password: Optional[str] = None,
    safe_mode: bool = True,
    **kwargs
) -> Any:
    """
    Deserialize an object from a file.
    
    Args:
        filepath: Path to the serialized data file
        password: Password for decryption (if data is encrypted)
        safe_mode: If True, restricts certain operations for security
        **kwargs: Additional format-specific options
        
    Returns:
        Deserialized object
        
    Raises:
        DeserializationError: If deserialization or file reading fails
    """
    try:
        filepath = Path(filepath)
        
        if not filepath.exists():
            raise FileNotFoundError(f"File not found: {filepath}")
        
        with open(filepath, 'rb') as f:
            serialized = f.read()
        
        return deserialize(serialized, password=password, safe_mode=safe_mode, **kwargs)
    
    except Exception as e:
        logger.error(f"Failed to deserialize from file {filepath}: {str(e)}", exc_info=True)
        if isinstance(e, (SecurityError, UnsupportedFormatError)):
            raise
        raise DeserializationError(f"Failed to deserialize from file: {str(e)}") from e


def serialize_versioned(
    obj: Any,
    version: str,
    **kwargs
) -> bytes:
    """
    Serialize an object with version information.
    
    Args:
        obj: Object to serialize
        version: Version string to include in metadata
        **kwargs: Additional serialization options
        
    Returns:
        Serialized bytes with version information
    """
    # Add version to the object metadata
    obj_with_version = {
        "data": obj,
        "__version__": version,
        "__timestamp__": datetime.utcnow().isoformat()
    }
    
    return serialize(obj_with_version, **kwargs)


def deserialize_versioned(
    data: bytes,
    min_version: Optional[str] = None,
    max_version: Optional[str] = None,
    **kwargs
) -> tuple[Any, str]:
    """
    Deserialize versioned data with version compatibility checks.
    
    Args:
        data: Serialized bytes
        min_version: Minimum acceptable version (optional)
        max_version: Maximum acceptable version (optional)
        **kwargs: Additional deserialization options
        
    Returns:
        Tuple of (deserialized object, version string)
        
    Raises:
        VersionMismatchError: If version constraints are not met
    """
    result = deserialize(data, **kwargs)
    
    if not isinstance(result, dict) or "__version__" not in result:
        raise DeserializationError("Data does not contain version information")
    
    version = result["__version__"]
    
    # Check version constraints
    if min_version and version < min_version:
        raise VersionMismatchError(f"Data version {version} is older than minimum required version {min_version}")
    
    if max_version and version > max_version:
        raise VersionMismatchError(f"Data version {version} is newer than maximum supported version {max_version}")
    
    return result.get("data"), version


def convert_format(
    data: bytes,
    target_format: Union[str, SerializationFormat],
    password: Optional[str] = None,
    new_password: Optional[str] = None,
    **kwargs
) -> bytes:
    """
    Convert serialized data from one format to another.
    
    Args:
        data: Serialized bytes
        target_format: Format to convert to
        password: Password for decryption (if data is encrypted)
        new_password: Password for encryption of the new format (if needed)
        **kwargs: Additional serialization options
        
    Returns:
        Serialized bytes in the target format
    """
    # Deserialize the original data
    obj = deserialize(data, password=password)
    
    # Serialize to the target format
    return serialize(
        obj, 
        format=target_format, 
        encrypt=new_password is not None,
        password=new_password,
        **kwargs
    )


# Custom JSON serializers/deserializers imported from neuroca.core.utils.json_serialization