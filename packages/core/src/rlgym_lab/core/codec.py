"""State codecs: the one piece that knows a specific state type (ADR 010).

The format is in ``docs/specs/state-codec.md``.
"""

import dataclasses
import operator
import types
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from enum import Enum
from typing import Annotated, Any, Generic, Literal, NamedTuple, TypeAlias, TypeVar, Union, cast, get_args, get_origin
from typing import get_type_hints as _get_type_hints

import numpy as np

Plain: TypeAlias = "bool | int | float | str | np.ndarray[Any, Any] | list[Plain] | dict[str, Plain] | None"
"""What step records may hold."""

JsonSchema: TypeAlias = dict[str, Any]
StateT = TypeVar("StateT")


class StateCodec(ABC, Generic[StateT]):
    """Turns states into plain data and back.

    Subclasses set ``id`` (such as ``rocket-league/gamestate``) and ``version``, which goes up
    when the format of :meth:`encode` changes.
    """

    id: str
    version: int

    @abstractmethod
    def encode(self, state: StateT) -> dict[str, Plain]:
        """Turn a state into plain data. It is called at every step, so it must be cheap.

        The result must not share anything with the state: many engines change the same state
        object at every step.

        :param state: the state.
        :type state: StateT
        :return: numbers, bools, strings, numpy arrays, and dicts or lists of those.
        :rtype: dict[str, Plain]
        """

    @abstractmethod
    def decode(self, data: Mapping[str, Plain]) -> StateT:
        """Turn plain data back into a state. ``decode(encode(state))`` is equivalent to ``state``.

        :param data: what :meth:`encode` returned, perhaps edited.
        :type data: Mapping[str, Plain]
        :return: a new state.
        :rtype: StateT
        """

    @abstractmethod
    def schema(self) -> JsonSchema:
        """Describe what :meth:`encode` returns.

        :return: a JSON Schema, with optional ``x-`` hints for the UI.
        :rtype: JsonSchema
        """

    def validate(self, data: Mapping[str, Plain]) -> list[str]:
        """Check what the schema can't express, before a state is applied.

        :param data: the data to check. It already matches the schema.
        :type data: Mapping[str, Plain]
        :return: what is wrong, in words the user can read. Empty when it is valid.
        :rtype: list[str]
        """
        return []

    def migrate(self, data: Mapping[str, Plain], from_version: int) -> dict[str, Plain] | None:
        """Update data recorded with an older version of the codec.

        :param data: the recorded data.
        :type data: Mapping[str, Plain]
        :param from_version: the version of the codec that recorded it.
        :type from_version: int
        :return: the same data in the current format, or None if it can only be viewed.
        :rtype: dict[str, Plain] | None
        """
        return None


@dataclasses.dataclass(frozen=True)
class Hint:
    """Improves how the UI shows a field. Every part is optional.

    :param unit: such as ``m`` or ``rad``.
    :param range: the lowest and highest value of the UI's control, or one pair per element. It
        doesn't limit the values that are accepted.
    :param group: a title to show the field under.
    :param widget: the UI control to use.
    :param read_only: the engine computes it: shown, not editable.
    """

    unit: str | None = None
    range: tuple[float, float] | tuple[tuple[float, float], ...] | None = None
    group: str | None = None
    widget: str | None = None
    read_only: bool = False

    def schema(self) -> JsonSchema:
        """The hint as JSON Schema keys.

        :return: only the parts that are set.
        :rtype: JsonSchema
        """
        hints = {"x-unit": self.unit, "x-range": self.range, "x-group": self.group, "x-widget": self.widget}
        schema: JsonSchema = {key: value for key, value in hints.items() if value is not None}
        return schema | {"readOnly": True} if self.read_only else schema


def codec_from_dataclass(
    state_type: type[StateT], id: str, version: int = 1, hints: Mapping[str, Hint] | None = None
) -> StateCodec[StateT]:
    """Build a codec from the type hints of a dataclass.

    Fields can be numbers, bools, strings, enums, ``Literal``, numpy arrays, other dataclasses, and
    lists, tuples, dicts with string keys or ``| None`` of those.

    :param state_type: the state's class.
    :type state_type: type[StateT]
    :param id: the codec's id, such as ``my-env/state``.
    :type id: str
    :param version: the codec's version. Raise it when the dataclass changes.
    :type version: int
    :param hints: UI hints by field, such as ``{"cart.x": Hint(unit="m")}``. Optional: a field can
        also carry its own, with ``Annotated[float, Hint(unit="m")]``.
    :type hints: Mapping[str, Hint] | None
    :return: the codec.
    :rtype: StateCodec[StateT]
    :raises TypeError: if a field has a type it can't handle. Write a :class:`StateCodec` then.
    :raises ValueError: if a hint names a field that doesn't exist.
    """
    if not _is_dataclass(state_type):
        raise TypeError(f"{state_type.__qualname__} is not a dataclass")
    unused = dict(hints or {})
    converter = _dataclass_converter(state_type, "", unused, ())
    if unused:
        raise ValueError(f"no such field in {state_type.__qualname__}: {', '.join(unused)}")
    return _DataclassCodec(id, version, converter)


class _Converter(NamedTuple):
    encode: Callable[[Any], Any]
    decode: Callable[[Any], Any]
    schema: JsonSchema
    optional: bool = False


class _DataclassCodec(StateCodec[Any]):
    def __init__(self, id: str, version: int, converter: _Converter) -> None:
        self.id = id
        self.version = version
        self._converter = converter

    def encode(self, state: Any) -> dict[str, Plain]:
        return self._converter.encode(state)

    def decode(self, data: Mapping[str, Plain]) -> Any:
        return self._converter.decode(data)

    def schema(self) -> JsonSchema:
        return self._converter.schema


def _is_dataclass(hint: Any) -> bool:
    return isinstance(hint, type) and dataclasses.is_dataclass(hint)


def _dataclass_converter(cls: type[Any], path: str, hints: dict[str, Hint], parents: tuple[Any, ...]) -> _Converter:
    where = path or cls.__qualname__
    if cls in parents:
        raise TypeError(f"{where}: {cls.__qualname__} contains itself")
    if not cast(Any, cls).__dataclass_params__.init:
        raise TypeError(f"{where}: {cls.__qualname__} has no __init__ made by @dataclass")
    try:
        annotations = _get_type_hints(cls, include_extras=True)
    except NameError as error:
        raise TypeError(f"{where}: a type hint can't be read: {error}") from error

    fields = dataclasses.fields(cls)
    converters = {
        field.name: _converter(annotations[field.name], f"{path}.{field.name}".lstrip("."), hints, (*parents, cls))
        for field in fields
    }
    encoders = [(name, converter.encode) for name, converter in converters.items()]
    decoders = [(field.name, converters[field.name], field.init) for field in fields]

    def encode(value: Any) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for name, encode_field in encoders:
            try:
                result[name] = encode_field(getattr(value, name))
            except (TypeError, ValueError, AttributeError) as error:
                raise _in_field(name, error) from error
        return result

    def decode(data: Any) -> Any:
        if not isinstance(data, Mapping):
            raise TypeError(f"expected an object, got {data!r}")
        data = cast(Mapping[str, Any], data)
        unknown = data.keys() - converters.keys()
        if unknown:
            raise ValueError(f"unknown field: {', '.join(sorted(unknown))}")
        arguments: dict[str, Any] = {}
        computed: dict[str, Any] = {}  # fields the dataclass doesn't take as arguments
        for name, converter, init in decoders:
            # A JSON Merge Patch can't set null: it removes the key.
            if name not in data and not converter.optional:
                raise ValueError(f"missing field: {name}")
            try:
                (arguments if init else computed)[name] = converter.decode(data.get(name))
            except (TypeError, ValueError) as error:
                raise _in_field(name, error) from error
        state = cls(**arguments)
        for name, value in computed.items():
            object.__setattr__(state, name, value)  # works on frozen dataclasses too
        return state

    schema: JsonSchema = {
        "type": "object",
        "title": cls.__name__,
        "properties": {name: converter.schema for name, converter in converters.items()},
        "required": [name for name, converter in converters.items() if not converter.optional],
        "additionalProperties": False,
    }
    return _Converter(encode, decode, schema)


class _FieldError(ValueError):
    def __init__(self, path: str, problem: str) -> None:
        super().__init__(f"{path}: {problem}")
        self.path = path
        self.problem = problem


def _in_field(name: str, error: Exception) -> _FieldError:
    if isinstance(error, _FieldError):
        return _FieldError(f"{name}.{error.path}", error.problem)
    return _FieldError(name, str(error))


def _converter(hint: Any, path: str, hints: dict[str, Hint], parents: tuple[Any, ...]) -> _Converter:
    own = hints.pop(path, None)
    hint = _without_alias(hint)
    if get_origin(hint) is Annotated:
        hint, *extras = get_args(hint)
        own = own or next((extra for extra in extras if isinstance(extra, Hint)), None)
        hint = _without_alias(hint)
    converter = _bare_converter(hint, path, hints, parents)
    return converter._replace(schema=converter.schema | own.schema()) if own else converter


def _without_alias(hint: Any) -> Any:
    """Replace ``type X = ...`` with what it stands for. ``NDArray`` is one in recent numpy versions."""
    while True:
        if hasattr(hint, "__value__") and get_origin(hint) is None:
            hint = hint.__value__
        elif hasattr(get_origin(hint), "__value__"):
            hint = get_origin(hint).__value__[get_args(hint)]
        else:
            return hint


def _bare_converter(hint: Any, path: str, hints: dict[str, Hint], parents: tuple[Any, ...]) -> _Converter:
    if hint in _SCALARS:
        return _SCALARS[hint]
    if _is_dataclass(hint):
        return _dataclass_converter(hint, path, hints, parents)
    if isinstance(hint, type) and issubclass(hint, Enum):
        return _enum_converter(hint, path)

    origin, args = get_origin(hint), get_args(hint)
    if hint is np.ndarray or origin is np.ndarray:
        return _array_converter(args)
    if origin is Literal and all(type(arg) in (bool, int, str) for arg in args):
        return _choice_converter({arg: arg for arg in args})
    if origin in (Union, types.UnionType) and len(args) == 2 and type(None) in args:
        inner = args[0] if args[1] is type(None) else args[1]
        return _optional_converter(_converter(inner, path, hints, parents))
    if origin is dict and args[0] is str:
        return _dict_converter(_converter(args[1], path, hints, parents))
    if origin is list or (origin is tuple and len(args) == 2 and args[1] is Ellipsis):
        return _list_converter(_converter(args[0], path, hints, parents), origin)
    if origin is tuple and args and args != ((),):
        return _tuple_converter([_converter(arg, path, hints, parents) for arg in args])
    name = getattr(cast(Any, hint), "__qualname__", None) if origin is None else None
    raise TypeError(f"{path}: codec_from_dataclass can't handle {name or hint}, write a StateCodec instead")


def _to_float(value: Any) -> float:
    # An int is fine: 0 is often written for 0.0. Text is not, although float() accepts it.
    if isinstance(value, (str, bytes)):
        raise TypeError(f"expected a number, got {value!r}")
    return float(value)


def _to_int(value: Any) -> int:
    if isinstance(value, float) and value.is_integer():
        return int(value)  # JSON doesn't tell 1.0 from 1
    try:
        return operator.index(cast(Any, value))
    except TypeError:
        raise TypeError(f"expected a whole number, got {value!r}") from None


def _to_bool(value: Any) -> bool:
    if not isinstance(value, (bool, np.bool_)):
        raise TypeError(f"expected true or false, got {value!r}")
    return bool(cast(Any, value))


def _to_str(value: Any) -> str:
    if not isinstance(value, str):
        raise TypeError(f"expected text, got {value!r}")
    return value


_SCALARS: dict[Any, _Converter] = {
    float: _Converter(_to_float, _to_float, {"type": "number"}),
    int: _Converter(_to_int, _to_int, {"type": "integer"}),
    bool: _Converter(_to_bool, _to_bool, {"type": "boolean"}),
    str: _Converter(_to_str, _to_str, {"type": "string"}),
}


def _enum_converter(cls: type[Enum], path: str) -> _Converter:
    if not all(type(member.value) in (bool, int, str) for member in cls):
        raise TypeError(f"{path}: the values of {cls.__qualname__} must be whole numbers, bools or text")
    choice = _choice_converter({member.value: member for member in cls})

    def encode(value: Any) -> Any:
        return cls(value).value

    return choice._replace(encode=encode, schema=choice.schema | {"x-names": [member.name for member in cls]})


def _choice_converter(choices: dict[Any, Any]) -> _Converter:
    def decode(value: Any) -> Any:
        if isinstance(value, (list, dict, np.ndarray)) or value not in choices:
            raise ValueError(f"expected one of {', '.join(map(repr, choices))}, got {value!r}")
        return choices[value]

    return _Converter(decode, decode, {"enum": list(choices)})


def _array_converter(args: tuple[Any, ...]) -> _Converter:
    # NDArray[np.float32] is ndarray[<shape>, dtype[float32]]. Without a type, any is kept.
    scalar = get_args(args[1])[0] if len(args) == 2 and get_args(args[1]) else None
    try:
        dtype = np.dtype(scalar) if scalar in np.sctypeDict.values() else None
    except TypeError:
        dtype = None

    def copy(value: Any) -> Any:
        return np.array(value, dtype=dtype)  # a list is fine: that is what the UI sends

    return _Converter(copy, copy, {"type": "array"})


def _optional_converter(inner: _Converter) -> _Converter:
    def encode(value: Any) -> Any:
        return None if value is None else inner.encode(value)

    def decode(value: Any) -> Any:
        return None if value is None else inner.decode(value)

    return _Converter(encode, decode, {"anyOf": [inner.schema, {"type": "null"}]}, optional=True)


def _dict_converter(inner: _Converter) -> _Converter:
    def apply(convert: Callable[[Any], Any]) -> Callable[[Any], Any]:
        def convert_all(value: Any) -> Any:
            if not isinstance(value, Mapping):
                raise TypeError(f"expected an object, got {value!r}")
            return {_to_str(key): convert(item) for key, item in cast(Mapping[Any, Any], value).items()}

        return convert_all

    return _Converter(
        apply(inner.encode), apply(inner.decode), {"type": "object", "additionalProperties": inner.schema}
    )


def _check_sequence(value: Any) -> Any:
    if not isinstance(value, (list, tuple, np.ndarray)):
        raise TypeError(f"expected a list, got {value!r}")
    return cast(Any, value)


def _list_converter(inner: _Converter, cls: type[Any]) -> _Converter:
    def encode(value: Any) -> Any:
        return [inner.encode(item) for item in _check_sequence(value)]

    def decode(value: Any) -> Any:
        return cls(inner.decode(item) for item in _check_sequence(value))

    return _Converter(encode, decode, {"type": "array", "items": inner.schema})


def _tuple_converter(inner: list[_Converter]) -> _Converter:
    def check(value: Any) -> Any:
        if len(_check_sequence(value)) != len(inner):
            raise ValueError(f"expected {len(inner)} values, got {len(value)}")
        return value

    def encode(value: Any) -> Any:
        return [converter.encode(item) for converter, item in zip(inner, check(value), strict=True)]

    def decode(value: Any) -> Any:
        return tuple(converter.decode(item) for converter, item in zip(inner, check(value), strict=True))

    schemas = [converter.schema for converter in inner]
    same = all(schema == schemas[0] for schema in schemas)
    items: JsonSchema = {"items": schemas[0]} if same else {"prefixItems": schemas}
    return _Converter(encode, decode, {"type": "array", **items, "minItems": len(inner), "maxItems": len(inner)})
