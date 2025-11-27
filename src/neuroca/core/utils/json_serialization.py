"""
JSON serialization helpers for Neuroca.

This module encapsulates JSON encoding/decoding helpers that were previously
embedded in serialization.py. Extracting them keeps files modular and
under the 500-LOC limit per project architecture rules.
"""

from __future__ import annotations

import base64
import io
import json
import logging
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Dict

import numpy as np

logger = logging.getLogger(__name__)


def _serialize_numpy(obj: np.ndarray) -> dict[str, Any]:
    """
    Serialize a NumPy array to a dictionary.
    """
    buffer = io.BytesIO()
    np.save(buffer, obj, allow_pickle=False)
    buffer.seek(0)

    return {
        "__numpy__": True,
        "data": base64.b64encode(buffer.read()).decode("ascii"),
        "dtype": str(obj.dtype),
        "shape": obj.shape,
    }


def _deserialize_numpy(data: dict[str, Any]) -> np.ndarray:
    """
    Deserialize a NumPy array from a dictionary.
    """
    buffer = io.BytesIO(base64.b64decode(data["data"]))
    return np.load(buffer, allow_pickle=False)


def _serialize_datetime(obj: datetime) -> dict[str, Any]:
    """
    Serialize a datetime object to a dictionary.
    """
    return {
        "__datetime__": True,
        "data": obj.isoformat(),
    }


def _deserialize_datetime(data: dict[str, Any]) -> datetime:
    """
    Deserialize a datetime object from a dictionary.
    """
    return datetime.fromisoformat(data["data"])


class NCAJSONEncoder(json.JSONEncoder):
    """Custom JSON encoder for NCA-specific types."""

    def default(self, obj: Any) -> Any:
        """
        Encode special types to JSON-compatible formats.
        """
        if isinstance(obj, np.ndarray):
            return _serialize_numpy(obj)
        elif isinstance(obj, datetime):
            return _serialize_datetime(obj)
        elif isinstance(obj, Enum):
            return {"__enum__": True, "name": obj.__class__.__name__, "value": obj.value}
        elif isinstance(obj, set):
            return {"__set__": True, "items": list(obj)}
        elif isinstance(obj, bytes):
            return {"__bytes__": True, "data": base64.b64encode(obj).decode("ascii")}
        elif isinstance(obj, Path):
            return {"__path__": True, "data": str(obj)}
        elif hasattr(obj, "__serialize__") and callable(obj.__serialize__):
            return obj.__serialize__()

        return super().default(obj)


def _json_object_hook(data: dict[str, Any]) -> Any:
    """
    Custom object hook for JSON deserialization.
    """
    if "__numpy__" in data:
        return _deserialize_numpy(data)
    elif "__datetime__" in data:
        return _deserialize_datetime(data)
    elif "__enum__" in data:
        # Simplified approach; production use should prefer a registry of enum classes
        for enum_class in Enum.__subclasses__():
            if enum_class.__name__ == data["name"]:
                try:
                    return enum_class(data["value"])
                except Exception:
                    break
        logger.warning("Could not resolve enum class %s", data.get("name"))
        return data
    elif "__set__" in data:
        return set(data["items"])
    elif "__bytes__" in data:
        return base64.b64decode(data["data"])
    elif "__path__" in data:
        return Path(data["data"])

    return data


# Optional registries mirroring prior module-level constants for compatibility
CUSTOM_SERIALIZERS: Dict[type, Any] = {
    np.ndarray: _serialize_numpy,
    datetime: _serialize_datetime,
}

CUSTOM_DESERIALIZERS: Dict[str, Any] = {
    "__numpy__": _deserialize_numpy,
    "__datetime__": _deserialize_datetime,
}


__all__ = [
    "NCAJSONEncoder",
    "_json_object_hook",
    "_serialize_numpy",
    "_deserialize_numpy",
    "_serialize_datetime",
    "_deserialize_datetime",
    "CUSTOM_SERIALIZERS",
    "CUSTOM_DESERIALIZERS",
]