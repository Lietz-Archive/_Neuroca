import pytest

from neuroca.core.utils.serialization import (
    serialize,
    deserialize,
    SerializationFormat,
    SecurityError,
)


class MyBox:
    """Simple class used to validate restricted pickle allowlisting."""

    def __init__(self, x: int):
        self.x = x

    def __repr__(self) -> str:
        return f"MyBox(x={self.x})"


def test_pickle_safe_mode_denied():
    """Pickle deserialization must be blocked when safe_mode=True."""
    obj = {"a": 1, "b": [1, 2, 3]}
    data = serialize(obj, format=SerializationFormat.PICKLE, compress=False, encrypt=False)

    with pytest.raises(SecurityError):  # [python.deserialize()]\(_Neuroca/src/neuroca/core/utils/serialization.py:420)
        deserialize(data, safe_mode=True)


def test_pickle_disallows_custom_class_by_default():
    """Without allowlisting, custom classes must be rejected by the restricted unpickler."""
    box = MyBox(42)
    data = serialize(box, format=SerializationFormat.PICKLE)

    with pytest.raises(SecurityError):
        # No allowed_modules passed; custom class resolution should be blocked
        deserialize(data, safe_mode=False)


def test_pickle_allows_allowlisted_module_and_name():
    """Allowlisting specific module.symbol enables safe deserialization of targeted classes."""
    box = MyBox(123)
    data = serialize(box, format=SerializationFormat.PICKLE)

    allowed = {MyBox.__module__: {MyBox.__name__}}
    out = deserialize(data, safe_mode=False, allowed_modules=allowed)  # [python._restricted_pickle_loads()]\(_Neuroca/src/neuroca/core/utils/serialization.py:354)

    assert isinstance(out, MyBox)
    assert out.x == 123


def test_pickle_allows_builtins_containers_and_scalars():
    """Builtins collection/scalar types should deserialize under restricted unpickler defaults."""
    obj = [1, 2, ("x", "y"), {"k": 3.14, "t": True}, {"set", "of", "values"}]
    data = serialize(obj, format=SerializationFormat.PICKLE)

    out = deserialize(data, safe_mode=False)
    # Sets compare by value; ensure types/values preserved
    assert isinstance(out, list)
    assert out[0:2] == [1, 2]
    assert out[2] == ("x", "y")
    assert out[3]["k"] == 3.14 and out[3]["t"] is True
    assert isinstance(out[4], set)
    assert {"set", "of", "values"}.issubset(out[4])