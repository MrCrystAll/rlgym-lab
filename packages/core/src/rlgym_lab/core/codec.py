"""State codecs: the one piece that knows a specific state type (ADR 010).

They are described in ``docs/specs/state-codec.md``.
"""

import dataclasses
import json
from abc import ABC, abstractmethod
from collections.abc import Mapping
from functools import cached_property
from typing import Any, Generic, TypeVar, cast

from pydantic import PydanticUserError, TypeAdapter, ValidationError
from rlgym_lab.core.errors import describe_errors

StateT = TypeVar("StateT")
ModelT = TypeVar("ModelT")


class InvalidStateError(ValueError):
    """Data that can't be turned into a state.

    :param reasons: what is wrong, in words the user can read.
    :type reasons: list[str]
    """

    def __init__(self, reasons: list[str]) -> None:
        super().__init__("; ".join(reasons))
        self.reasons = reasons


class StateCodec(ABC, Generic[StateT, ModelT]):
    """Turns states into plain data and back, through a pydantic model of the state.

    Subclasses set ``id`` (such as ``rocket-league/gamestate``), ``version``, which goes up when
    the model changes, and ``model``: a ``BaseModel``, or a dataclass pydantic can read. The model's
    validators decide which states are valid.
    """

    id: str
    version: int
    model: type[ModelT]

    @abstractmethod
    def encode(self, state: StateT) -> ModelT:
        """Describe a state with the model. It is called at every step, so it must be cheap.

        :param state: the state.
        :type state: StateT
        :return: an instance of the model. It may share values with the state.
        :rtype: ModelT
        """

    @abstractmethod
    def decode(self, model: ModelT) -> StateT:
        """Build a state from the model. ``decode(encode(state))`` is equivalent to ``state``.

        :param model: a valid instance of the model.
        :type model: ModelT
        :return: a new state.
        :rtype: StateT
        """

    def migrate(self, data: Mapping[str, Any], from_version: int) -> dict[str, Any] | None:
        """Update data recorded with an older version of the codec.

        :param data: the recorded data.
        :type data: Mapping[str, Any]
        :param from_version: the version of the codec that recorded it.
        :type from_version: int
        :return: the same data in the current format, or None if it can only be viewed.
        :rtype: dict[str, Any] | None
        """
        return None

    @cached_property
    def _adapter(self) -> TypeAdapter[ModelT]:
        try:
            return TypeAdapter(self.model)
        except (PydanticUserError, NameError) as error:
            reason = str(error).partition("\n")[0]
            raise TypeError(f"pydantic can't read {self.model.__qualname__}: {reason}") from error

    def dump(self, state: StateT) -> dict[str, Any]:
        """Turn a state into plain data: numbers, bools, text, and dicts or lists of those.

        The result shares nothing with the state, because many engines change the same state object
        at every step.

        :param state: the state.
        :type state: StateT
        :return: the data to send or record.
        :rtype: dict[str, Any]
        :raises ValueError: if the model holds a value of the wrong type.
        """
        return self._adapter.dump_python(self.encode(state), mode="json", warnings="error")

    def load(self, data: Mapping[str, Any]) -> StateT:
        """Check plain data and turn it back into a state.

        An unknown field is an error, so a misspelled one is never ignored. Otherwise the model
        decides: by default pydantic reads ``"5"`` as a number, and ``strict=True`` in the model's
        config refuses it.

        :param data: what :meth:`dump` returned, perhaps edited.
        :type data: Mapping[str, Any]
        :return: a new state.
        :rtype: StateT
        :raises InvalidStateError: if the data doesn't fit the model.
        """
        # Through JSON, because a strict model otherwise refuses a list where a tuple is expected, and
        # a dict where a dataclass is.
        try:
            model = self._adapter.validate_json(json.dumps(data), extra="forbid")
        except ValidationError as error:
            raise InvalidStateError(describe_errors(error)) from error
        return self.decode(model)

    def schema(self) -> dict[str, Any]:
        """Describe the data, for the UI's form.

        :return: a JSON Schema, with the ``x-`` hints of the model's fields.
        :rtype: dict[str, Any]
        """
        return self._adapter.json_schema()


def merge_patch(data: Any, patch: Any) -> Any:
    """Apply an edit to plain data, as JSON Merge Patch (RFC 7386) describes it.

    Dicts are merged, and everything else is replaced whole, lists included. ``None`` removes a key.

    :param data: the data. It is not changed.
    :type data: Any
    :param patch: the edit, such as ``{"ball": {"position": [0, 0, 500]}}``.
    :type patch: Any
    :return: the edited data.
    :rtype: Any
    """
    if not isinstance(patch, dict):
        return patch
    merged: dict[str, Any] = dict(cast(dict[str, Any], data)) if isinstance(data, dict) else {}
    for key, value in cast(dict[str, Any], patch).items():
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = merge_patch(merged.get(key), value)
    return merged


def codec_from_dataclass(state_type: type[StateT], id: str, version: int = 1) -> StateCodec[StateT, StateT]:
    """Build a codec for a state that is a dataclass pydantic can read as it is.

    Write a :class:`StateCodec` with its own model when the state holds numpy arrays or live
    objects, has fields its ``__init__`` doesn't take, or needs validators or UI hints it doesn't
    have.

    :param state_type: the state's class.
    :type state_type: type[StateT]
    :param id: the codec's id, such as ``my-env/state``.
    :type id: str
    :param version: the codec's version. Raise it when the dataclass changes.
    :type version: int
    :return: the codec.
    :rtype: StateCodec[StateT, StateT]
    :raises TypeError: if the class is not a dataclass, or pydantic can't read it.
    """
    if not dataclasses.is_dataclass(state_type):
        raise TypeError(f"{state_type.__qualname__} is not a dataclass")
    codec = _DataclassCodec(state_type, id, version)
    codec.schema()  # reads the whole class, so a problem shows now and not at the first step
    return codec


class _DataclassCodec(StateCodec[StateT, StateT]):
    def __init__(self, state_type: type[StateT], id: str, version: int) -> None:
        self.model = state_type
        self.id = id
        self.version = version

    def encode(self, state: StateT) -> StateT:
        return state

    def decode(self, model: StateT) -> StateT:
        return model
