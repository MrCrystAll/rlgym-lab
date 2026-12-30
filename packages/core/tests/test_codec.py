import math
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any

import pytest
from pydantic import BaseModel, Field, field_validator
from rlgym_lab.core.codec import InvalidStateError, StateCodec, codec_from_dataclass


class Team(IntEnum):
    BLUE = 0
    ORANGE = 1


@dataclass
class Car:
    x: float
    team: Team


@dataclass
class State:
    tick: int
    cars: dict[str, Car]
    position: tuple[float, float]
    path: list[float]
    winner: Team | None = None


def make_state() -> State:
    return State(3, {"blue-0": Car(2, Team.BLUE)}, (0.5, math.inf), [1.0])


codec = codec_from_dataclass(State, "test/state")


def test_dataclass_round_trip() -> None:
    data = codec.dump(make_state())
    assert data == {
        "tick": 3,
        "cars": {"blue-0": {"x": 2.0, "team": 0}},
        "position": [0.5, math.inf],
        "path": [1.0],
        "winner": None,
    }
    again = codec.load(data)
    assert again == make_state()
    assert again.cars["blue-0"].team is Team.BLUE


def test_data_does_not_follow_the_state() -> None:
    # Engines often change the same state object at every step.
    state = make_state()
    data = codec.dump(state)
    state.cars["blue-0"].x = 7
    state.path.append(7)
    assert data == codec.dump(make_state())


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"tick": 1.5}, "tick: Input should be a valid integer, got a number with a fractional part"),
        ({"cars": {"blue-0": {"team": 0}}}, "cars.blue-0.x: is missing"),
        ({"position": [1.0]}, "position[1]: is missing"),
        ({"ball": 1}, "ball: is not a known name"),
    ],
)
def test_wrong_data_is_refused(change: dict[str, Any], expected: str) -> None:
    with pytest.raises(InvalidStateError) as error:
        codec.load({**codec.dump(make_state()), **change})
    assert error.value.reasons == [expected]


def test_wrong_value_in_a_state_is_refused() -> None:
    state: Any = make_state()
    state.tick = "three"
    with pytest.raises(ValueError, match="tick"):
        codec.dump(state)


@dataclass
class Live:
    world: object
    engine: "Engine"


class Engine:
    pass


@pytest.mark.parametrize(
    ("cls", "expected"), [(Live, "pydantic can't read Live: .*Engine"), (Engine, "Engine is not a dataclass")]
)
def test_unreadable_class_is_refused_at_once(cls: type[Any], expected: str) -> None:
    with pytest.raises(TypeError, match=expected):
        codec_from_dataclass(cls, "a")


@dataclass
class Computed:
    x: float
    double: float = field(default=0.0, init=False)


def test_computed_field_is_not_lost_in_silence() -> None:
    computed = codec_from_dataclass(Computed, "a")
    with pytest.raises(InvalidStateError, match="double: is not a known name"):
        computed.load(computed.dump(Computed(1.0)))


class Lander:
    """A state pydantic can't read, like one that holds live physics objects."""

    def __init__(self, angle: float, speed: float) -> None:
        self.angle = angle
        self.speed = speed


class LanderModel(BaseModel):
    angle: float = Field(json_schema_extra={"x-unit": "rad"})
    speed: float

    @field_validator("speed")
    @classmethod
    def _check_speed(cls, value: float) -> float:
        if value < 0:
            raise ValueError("can't be negative")
        return value


class LanderCodec(StateCodec[Lander, LanderModel]):
    id = "lander"
    version = 1
    model = LanderModel

    def encode(self, state: Lander) -> LanderModel:
        return LanderModel(angle=state.angle, speed=state.speed)

    def decode(self, model: LanderModel) -> Lander:
        return Lander(model.angle, model.speed)


def test_codec_with_its_own_model() -> None:
    lander = LanderCodec()
    data = lander.dump(Lander(0.5, 2.0))
    assert data == {"angle": 0.5, "speed": 2.0}
    assert vars(lander.load(data)) == data
    assert lander.schema()["properties"]["angle"]["x-unit"] == "rad"
    with pytest.raises(InvalidStateError) as error:
        lander.load({"angle": "half", "speed": -1.0, "sped": 1})
    assert error.value.reasons == [
        "angle: Input should be a valid number, unable to parse string as a number",
        "speed: can't be negative",
        "sped: is not a known name",
    ]
