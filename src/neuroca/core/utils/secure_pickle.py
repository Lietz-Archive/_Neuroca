"""
Security-Scoped Pickle Utilities for Neuroca

These helpers provide an allowlist-based unpickler suitable for controlled
deserialization in contexts where raw pickle is unsafe. This module is
standalone (no imports from serialization) to avoid circular dependencies.
"""

from __future__ import annotations

import io
import pickle
from typing import Any, Dict, Optional, Set, Union


# Default builtin names allowed to be resolved by the unpickler.
# These are simple, side-effect-free types.
DEFAULT_ALLOWED_BUILTINS: Set[str] = {
    "bool",
    "bytes",
    "bytearray",
    "complex",
    "dict",
    "float",
    "frozenset",
    "int",
    "list",
    "range",
    "set",
    "slice",
    "str",
    "tuple",
}


class RestrictedUnpickler(pickle.Unpickler):
    """
    Restricted unpickler that resolves only:
      - A curated allowlist of builtins (DEFAULT_ALLOWED_BUILTINS or provided)
      - Explicitly allowlisted module symbols via allowed_modules

    Anything else raises error_cls.
    """

    def __init__(
        self,
        file: io.BytesIO,
        allowed_modules: Optional[Dict[str, Union[Set[str], str]]] = None,
        allowed_builtins: Optional[Set[str]] = None,
        error_cls: type[Exception] = RuntimeError,
    ) -> None:
        super().__init__(file)
        self._allowed_modules = allowed_modules
        self._allowed_builtins = allowed_builtins
        self._error_cls = error_cls

    def find_class(self, module: str, name: str):  # nosec B301 - resolution restricted by allowlists
        # Builtins: constrain to a safe set of types only
        if module == "builtins":
            allowed = self._allowed_builtins or DEFAULT_ALLOWED_BUILTINS
            if name in allowed:
                return getattr(__import__("builtins"), name)
            raise self._error_cls(f"Disallowed builtin during pickle load: {name}")

        # External modules: must be explicitly allowlisted
        if isinstance(self._allowed_modules, dict):
            allowed = self._allowed_modules.get(module)
            if allowed == "*" or (isinstance(allowed, set) and name in allowed):
                mod = __import__(module, fromlist=[name])
                return getattr(mod, name)

        # Any other global resolution is blocked
        raise self._error_cls(f"Disallowed pickle global: {module}.{name}")


def restricted_pickle_loads(
    serialized: bytes,
    *,
    allowed_modules: Optional[Dict[str, Union[Set[str], str]]] = None,
    allowed_builtins: Optional[Set[str]] = None,
    error_cls: type[Exception] = RuntimeError,
) -> Any:
    """
    Deserialize pickle bytes with a restricted unpickler.

    Args:
        serialized: The pickle-serialized bytes.
        allowed_modules: Mapping of module name to either:
            - a set of allowed symbol names within that module, or
            - the string "*" to allow all names in that module (use sparingly).
        allowed_builtins: Optional set of builtin names to allow. If not
            provided, DEFAULT_ALLOWED_BUILTINS is used.
        error_cls: Exception class to raise on disallowed resolution. Callers
            can pass a project-specific error type (e.g., SecurityError).

    Returns:
        The deserialized object if all resolutions pass the allowlists.

    Raises:
        error_cls: When a disallowed global/builtin is encountered.
        pickle.UnpicklingError: If the payload itself is invalid/corrupt.
    """
    unpickler = RestrictedUnpickler(
        io.BytesIO(serialized),
        allowed_modules=allowed_modules,
        allowed_builtins=allowed_builtins,
        error_cls=error_cls,
    )
    return unpickler.load()


__all__ = ["restricted_pickle_loads", "DEFAULT_ALLOWED_BUILTINS", "RestrictedUnpickler"]