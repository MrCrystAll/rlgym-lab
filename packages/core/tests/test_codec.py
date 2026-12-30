from __future__ import annotations

import sys
from dataclasses import dataclass, field, make_dataclass
from enum import IntEnum
from typing import Annotated, Any, Literal

import numpy as np
import pytest
from numpy.typing import NDArray
from rlgym_lab.core.codec import Hint, codec_from_dataclass


class Team(IntEnum):
    BLUE = 0
    ORANGE = 1


@dataclass
class Body:
    mass: float


@dataclass
class Car(Body):
    x: Annotated[float, Hint(unit="m", range=(-5, 5))]
    team: Team
    on_ground: bool = True


@dataclass
class State:
    tick: int
    cars: dict[str, Car]
    position: tuple[float, float, float]
    path: list[tuple[float, float]]
    pads: NDArray[np.float32] = field(compare=False)  # arrays have no single answer to ==
    mode: Literal["soccar", "hoops"] = "soccar"
    winner: Team | None = None
    speed: float = field(default=0.0, init=False)


def make_state() -> State:
    state = State(3, {"blue-0": Car(1.0, 2.0, Team.BLUE)}, (0.0, 1.0, 2.0), [(0.5, 1.5)], np.zeros(4, np.float32))
    state.speed = 9.0
    return state


codec = codec_from_dataclass(State, "test/state")


def test_round_trip() -> None:
    state = make_state()
    data = codec.encode(state)
    pads: Any = data.pop("pads")
    assert data == {
        "tick": 3,
        "cars": {"blue-0": {"mass": 1.0, "x": 2.0, "team": 0, "on_ground": True}},
        "position": [0.0, 1.0, 2.0],
        "path": [[0.5, 1.5]],
        "mode": "soccar",
        "winner": None,
        "speed": 9.0,
    }
    again = codec.decode({**data, "pads": pads})
    assert again.pads.dtype == np.float32 and np.array_equal(again.pads, state.pads)
    assert again == state
    assert again.cars["blue-0"].team is Team.BLUE


def test_encoded_data_does_not_follow_the_state() -> None:
    # Engines often change the same state object at every step.
    state = make_state()
    data = codec.encode(state)
    state.pads[0] = 7
    state.cars["blue-0"].x = 7
    state.path.append((7, 7))
    before: Any = codec.encode(make_state())
    assert np.array_equal(np.asarray(data.pop("pads")), before.pop("pads"))
    assert data == before


def test_values_keep_the_type_of_their_field() -> None:
    state: Any = make_state()
    state.speed = 0
    state.tick = np.int64(5)
    state.cars["blue-0"].on_ground = np.bool_(False)
    data: Any = codec.encode(state)
    assert type(data["speed"]) is float and type(data["tick"]) is int
    assert data["cars"]["blue-0"]["on_ground"] is False


def test_decode_accepts_what_the_ui_sends() -> None:
    data = codec.encode(make_state())
    del data["winner"]  # a JSON Merge Patch removes a key to set it to null
    state = codec.decode({**data, "tick": 4.0, "pads": [1, 2]})
    assert state.winner is None and state.tick == 4
    assert state.pads.dtype == np.float32


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"tick": 1.5}, "tick: expected a whole number, got 1.5"),
        ({"speed": "9"}, "speed: expected a number, got '9'"),
        ({"speed": None}, "speed: "),
        ({"mode": "rumble"}, "mode: expected one of 'soccar', 'hoops', got 'rumble'"),
        ({"position": [1.0]}, "position: expected 3 values, got 1"),
        ({"cars": {"blue-0": {"mass": 1.0}}}, "cars: missing field: x"),
        ({"ball": 1}, "unknown field: ball"),
    ],
)
def test_decode_errors_name_the_field(change: dict[str, Any], expected: str) -> None:
    with pytest.raises((TypeError, ValueError)) as error:
        codec.decode({**codec.encode(make_state()), **change})
    assert str(error.value).startswith(expected)


def test_schema() -> None:
    schema = codec.schema()
    assert schema["required"] == ["tick", "cars", "position", "path", "pads", "mode", "speed"]
    properties = schema["properties"]
    assert properties["position"] == {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3}
    car = properties["cars"]["additionalProperties"]["properties"]
    assert car["x"] == {"type": "number", "x-unit": "m", "x-range": (-5, 5)}
    assert car["team"] == {"enum": [0, 1], "x-names": ["BLUE", "ORANGE"]}


def test_hints_can_be_given_for_a_class_of_another_package() -> None:
    schema = codec_from_dataclass(Body, "a", hints={"mass": Hint(unit="kg", read_only=True)}).schema()
    assert schema["properties"]["mass"] == {"type": "number", "x-unit": "kg", "readOnly": True}
    with pytest.raises(ValueError, match="no such field in Body: mas"):
        codec_from_dataclass(Body, "a", hints={"mas": Hint()})


@pytest.mark.skipif(sys.version_info < (3, 12), reason="the type statement needs Python 3.12")
def test_type_aliases_are_followed() -> None:
    names: dict[str, Any] = {}
    exec("type Meters = float\ntype Pair[T] = tuple[T, T]\ntype Path = list[Pair[Meters]]", names)
    aliased: type[Any] = make_dataclass("Aliased", [("path", names["Path"])])
    codec = codec_from_dataclass(aliased, "a")
    assert codec.encode(codec.decode({"path": [[1, 2]]})) == {"path": [[1.0, 2.0]]}


@dataclass
class Node:
    next: Node | None


@dataclass
class Live:
    world: object


@dataclass(init=False)
class NoInit:
    x: float


@pytest.mark.parametrize(
    ("cls", "expected"),
    [
        (Node, "next: Node contains itself"),
        (Live, "world: codec_from_dataclass can't handle object, write a StateCodec instead"),
        (NoInit, "NoInit: NoInit has no __init__ made by @dataclass"),
        (int, "int is not a dataclass"),
    ],
)
def test_types_it_cannot_handle_are_refused_at_once(cls: type[Any], expected: str) -> None:
    with pytest.raises(TypeError) as error:
        codec_from_dataclass(cls, "a")
    assert str(error.value) == expected
