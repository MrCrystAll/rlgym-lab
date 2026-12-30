"""Plain values: the only ones a step record can hold (``docs/specs/observers.md``).

They are None, numbers, bools, text, arrays of numbers, and lists or dicts of those.
"""

import sys
from collections.abc import Callable
from typing import Any, cast

# What msgpack can write.
_SMALLEST, _BIGGEST = -(2**63), 2**64 - 1


class NotPlainError(TypeError):
    """A value that a step record can't hold.

    :param value: the value.
    :type value: Any
    """

    def __init__(self, value: Any) -> None:
        super().__init__(f"{describe_type(value)} is not a plain value")


def describe_type(value: Any) -> str:
    """Name the type of a value that isn't plain, for a message.

    :param value: the value.
    :type value: Any
    :return: its type, with the reason when the type alone isn't enough.
    :rtype: str
    """
    kind = cast(type[Any], type(value))
    if isinstance(value, dict):
        return "a dict with keys that aren't text"
    if isinstance(value, int):
        return "a number over 64 bits"
    if is_array(value):
        return f"an array of {value.dtype}"
    return kind.__qualname__ if kind.__module__ == "builtins" else f"{kind.__module__}.{kind.__qualname__}"


def is_array(value: Any) -> bool:
    """Tell whether a value is a numpy array. The core doesn't need numpy to be installed.

    :param value: the value.
    :type value: Any
    :return: True for an array.
    :rtype: bool
    """
    numpy: Any = sys.modules.get("numpy")
    return numpy is not None and isinstance(value, numpy.ndarray)


def _refuse(value: Any) -> Any:
    raise NotPlainError(value)


def to_plain(value: Any, convert: Callable[[Any], Any] = _refuse) -> Any:
    """Copy a value with only plain values in it.

    Tuples become lists, and numbers of numpy become normal ones. Arrays are kept, not copied.

    :param value: the value.
    :type value: Any
    :param convert: called with each value that isn't plain, however deep. What it returns is used
        instead. By default, it raises the error below.
    :type convert: Callable[[Any], Any]
    :return: the plain value.
    :rtype: Any
    :raises NotPlainError: for the first value that isn't plain, without ``convert``.
    """
    kind = cast(type[Any], type(value))
    if value is None or kind is float or kind is bool or kind is str:
        return value
    if isinstance(value, int):
        return int(value) if _SMALLEST <= value <= _BIGGEST else convert(value)
    if isinstance(value, float):
        return float(value)
    if isinstance(value, str):
        return str.__str__(value)
    if isinstance(value, dict):
        items = cast(dict[Any, Any], value)
        if not all(isinstance(key, str) for key in items):
            return convert(items)
        return {str.__str__(key): to_plain(item, convert) for key, item in items.items()}
    if isinstance(value, (list, tuple)):
        values = cast(list[Any], value)
        if set(map(type, values)) == {float}:
            return list(values)  # the usual obs, so keep it fast
        return [to_plain(item, convert) for item in values]
    if is_array(value):
        return value if value.dtype.kind in "biuf" and value.dtype.itemsize <= 8 else convert(value)
    numpy: Any = sys.modules.get("numpy")
    if numpy is not None and isinstance(value, numpy.generic):
        number: Any = value.item()
        if isinstance(number, (bool, int, float)):
            return number
    return convert(value)
