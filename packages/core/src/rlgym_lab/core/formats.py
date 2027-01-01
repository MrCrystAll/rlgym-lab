"""The formats of channels, as the ``channels`` event announces them.

A format is a name, or a dict with the format of each key:

- ``bool``, ``int64``, ``float64``, ``str``;
- ``nd:float32[92]`` for an array, with its type and shape;
- ``list<float64>`` for a list;
- ``map<str,float64>`` for a dict whose keys change, and ``codec:<id>@<version>`` for a state. They
  can't be seen in the values, so they come from the return type of the observer's ``collect``;
- ``any`` for values that have nothing in common;
- ``null`` while only None was seen.
"""

import re
from collections.abc import Callable, Iterable, Mapping
from functools import reduce
from inspect import unwrap
from types import UnionType
from typing import Annotated, Any, Literal, TypeAlias, TypeVar, Union, cast, get_args, get_origin

from rlgym_lab.core.plain import is_array
from typing_extensions import NotRequired, Required, get_type_hints, is_typeddict

Format: TypeAlias = Union[str, dict[str, "Format"]]  # noqa: UP007 - "str | …" fails at runtime with a name in quotes

# They mark the types of values whose format depends on the env, such as EncodedState.
STATE, OBS, ACTION, ENGINE_ACTION, REWARD = _MARKS = ("state", "obs", "action", "engine action", "reward")
UNKNOWN = "?"  # stands for a part that has to be found from the values. Never announced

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
    if isinstance(known, str) and known.startswith("map<str,") and isinstance(new, dict):
        items = common_format([known[8:-1], *new.values()])
        if not isinstance(items, str):
            items = "any"
        return None if items == "any" and known != "map<str,any>" else f"map<str,{items}>"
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


def annotation(function: Callable[..., Any], name: str) -> Any:
    """Read one type of a function, and only that one: the others may not exist at runtime.

    :param function: the function.
    :type function: Callable[..., Any]
    :param name: the argument, or ``return``.
    :type name: str
    :return: the type, or None if there is none.
    :rtype: Any
    :raises NameError: if it uses a name that only exists for type checkers.
    """
    function = unwrap(function)

    def only_one() -> None: ...

    only_one.__annotations__ = {key: item for key, item in function.__annotations__.items() if key == name}
    names = getattr(function, "__globals__", {})
    return get_type_hints(only_one, globalns=names, include_extras=True).get(name)


def format_of_type(kind: Any, env: Mapping[str, Format] | None = None) -> Format:
    """Find the format of the values of a type.

    :param kind: the type.
    :type kind: Any
    :param env: the known formats of the values that depend on the env, by mark.
    :type env: Mapping[str, Format] | None
    :return: its format, with :data:`UNKNOWN` where only the values can tell, such as for ``Any``.
    :rtype: Format
    :raises TypeError: if no plain value has this type.
    """
    origin, args = get_origin(kind), get_args(kind)
    if kind in _NAMES:
        return _NAMES[kind]
    if kind in (Any, object) or isinstance(kind, TypeVar) or _is_from_numpy(kind) or _is_from_numpy(origin):
        return UNKNOWN
    if hasattr(kind, "__value__"):  # "type X = …". Its class isn't the same in typing and typing_extensions
        return format_of_type(kind.__value__, env)
    if origin is Annotated:
        for note in args[1:]:
            if isinstance(note, str) and note in _MARKS:
                return (env or {}).get(note, UNKNOWN)
        return format_of_type(args[0], env)
    if origin in (Required, NotRequired):
        return format_of_type(args[0], env)
    if origin in (Union, UnionType):
        formats = [format_of_type(arg, env) for arg in args]
        return UNKNOWN if UNKNOWN in formats else common_format(formats)
    if origin is Literal:
        return common_format(map(format_of, args))
    if is_typeddict(kind):
        return {key: format_of_type(item, env) for key, item in get_type_hints(kind, include_extras=True).items()}
    if kind is dict or origin is dict:
        key, item = args or (str, Any)
        if key is not str:
            raise TypeError(f"{kind} has keys that aren't text")
        items = format_of_type(item, env)
        return f"map<str,{items if isinstance(items, str) and items != UNKNOWN else 'any'}>"
    if kind in (list, tuple) or origin in (list, tuple):
        formats = [format_of_type(arg, env) for arg in args if arg is not Ellipsis]
        if not formats or not all(map(is_known, formats)):
            return UNKNOWN
        items = common_format(formats)
        return f"list<{items if isinstance(items, str) else 'any'}>"
    raise TypeError(f"{kind} is not the type of a plain value")


def _is_from_numpy(kind: Any) -> bool:
    # Arrays, whose type doesn't tell the shape, and numbers, which become normal ones.
    return str(getattr(kind, "__module__", "")).split(".")[0] == "numpy"


def is_known(declared: Format) -> bool:
    """Tell whether a declared format is complete.

    :param declared: the format.
    :type declared: Format
    :return: False if a part has to be found from the values.
    :rtype: bool
    """
    if isinstance(declared, str):
        return declared != UNKNOWN
    return all(map(is_known, declared.values()))


def fill_unknown(declared: Format, found: Format) -> Format:
    """Complete a declared format with what the values show.

    :param declared: the format of the type.
    :type declared: Format
    :param found: the format of the values.
    :type found: Format
    :return: the declared format, with its unknown parts filled.
    :rtype: Format
    """
    if declared == UNKNOWN:
        return found
    if isinstance(declared, dict):
        values = found if isinstance(found, dict) else {}
        return {key: fill_unknown(item, values.get(key, "null")) for key, item in declared.items()}
    return declared
