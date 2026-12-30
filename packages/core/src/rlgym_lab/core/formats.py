"""The formats of channels, as the ``channels`` event announces them.

A format is a name, or a dict with the format of each key:

- ``bool``, ``int64``, ``float64``, ``str``;
- ``nd:float32[92]`` for an array, with its type and shape;
- ``list<float64>`` for a list;
- ``map<str,float64>`` for a dict whose keys change, ``codec:<id>@<version>`` for a state, and
  ``any``. An observer has to say these itself: they can't be seen in the values;
- ``null`` while only None was seen.
"""

import re
from collections.abc import Iterable
from functools import reduce
from typing import Any, TypeAlias, Union, cast

from rlgym_lab.core.plain import is_array

Format: TypeAlias = Union[str, dict[str, "Format"]]  # noqa: UP007 - "str | …" fails at runtime with a name in quotes

_NAMES: dict[type[Any], str] = {bool: "bool", int: "int64", float: "float64", str: "str", type(None): "null"}


def format_of(value: Any) -> Format:
    """Find the format of a plain value.

    :param value: the value, already plain.
    :type value: Any
    :return: its format.
    :rtype: Format
    """
    name = _NAMES.get(cast(type[Any], type(value)))
    if name is not None:
        return name
    if isinstance(value, dict):
        return {key: format_of(item) for key, item in cast(dict[str, Any], value).items()}
    if is_array(value):
        return f"nd:{value.dtype.name}[{','.join(map(str, value.shape))}]"
    kinds = set(map(type, value))
    items = (
        common_format(_NAMES[kind] for kind in kinds)
        if kinds <= _NAMES.keys()
        else common_format(format_of(item) for item in value)
    )
    return f"list<{items if isinstance(items, str) else 'any'}>"


def common_format(formats: Iterable[Format]) -> Format:
    """Find one format for several values, such as those of each agent.

    :param formats: the format of each value.
    :type formats: Iterable[Format]
    :return: their common format, or ``any`` if they have nothing in common.
    :rtype: Format
    """

    def merge(one: Format, other: Format) -> Format:
        merged = merge_formats(one, other)
        return "any" if merged is None else merged

    return reduce(merge, formats, "null")


def merge_formats(known: Format, new: Format) -> Format | None:
    """Complete a format with another one.

    Another size is not another format, and neither is None or a missing key. A number that was an
    integer until now may become a float.

    :param known: the format so far.
    :type known: Format
    :param new: the format of a new value.
    :type new: Format
    :return: the completed format, or None if the two don't go together.
    :rtype: Format | None
    """
    if known == new or new == "null":
        return known
    if known == "null":
        return new
    if known == "any" or new == "any":
        return "any"
    if isinstance(known, dict) and isinstance(new, dict):
        merged = dict(known)
        for key, item in new.items():
            part = merge_formats(known[key], item) if key in known else item
            if part is None:
                return None
            merged[key] = part
        return merged
    if isinstance(known, dict) or isinstance(new, dict):
        return None
    if {known, new} == {"int64", "float64"}:
        return "float64"
    if known.startswith("list<") and new.startswith("list<"):
        items = merge_formats(known[5:-1], new[5:-1])
        return None if items is None else f"list<{items}>"
    return known if _without_size(known) == _without_size(new) else None


def _without_size(name: str) -> str:
    return re.sub(r"\d+(?=[,\]])", "", name)
