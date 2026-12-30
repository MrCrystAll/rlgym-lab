"""Codecs on states as complicated as the ones real envs have."""

import json
import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Annotated, Any, Generic, Literal, TypeVar, cast

import numpy as np
import pytest
from numpy.typing import NDArray
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, PlainSerializer, PlainValidator, model_validator
from rlgym_lab.core.codec import InvalidStateError, StateCodec, codec_from_dataclass

# --- A Rocket League-like state: plain classes full of numpy arrays, with a model written for it ---


def to_python(value: Any) -> Any:
    return cast(Any, value).tolist() if isinstance(value, (np.ndarray, np.generic)) else value


Vector = Annotated[tuple[float, float, float], BeforeValidator(to_python)]
Matrix = Annotated[tuple[Vector, Vector, Vector], BeforeValidator(to_python)]


class Physics:
    def __init__(self, position: Any, rotation: Any) -> None:
        self.position: NDArray[np.float32] = np.array(position, np.float32)
        self.rotation: NDArray[np.float32] = np.array(rotation, np.float32)


class Car:
    def __init__(self, team: int, physics: Physics, boost: Any, on_ground: Any, touches: Any) -> None:
        self.team = team
        self.physics = physics
        self.boost = boost
        self.on_ground = on_ground
        self.touches = touches


class GameState:
    def __init__(self, ball: Physics, cars: dict[str, Car], pads: Any, last_touch: str | None) -> None:
        self.ball = ball
        self.cars = cars
        self.pads: NDArray[np.float32] = np.array(pads, np.float32)
        self.last_touch = last_touch


class PhysicsModel(BaseModel):
    position: Vector
    rotation: Matrix


class CarModel(BaseModel):
    team: Literal[0, 1]
    physics: PhysicsModel
    boost: float = Field(ge=0, le=100)
    on_ground: Annotated[bool, BeforeValidator(to_python)]
    touches: int


class GameModel(BaseModel):
    ball: PhysicsModel
    cars: dict[str, CarModel]
    pads: Annotated[list[float], BeforeValidator(to_python)] = Field(min_length=4, max_length=4)
    last_touch: str | None

    @model_validator(mode="after")
    def _check_last_touch(self) -> "GameModel":
        if self.last_touch is not None and self.last_touch not in self.cars:
            raise ValueError(f'"{self.last_touch}" has no car')
        return self


class GameCodec(StateCodec[GameState, GameModel]):
    id = "game/state"
    version = 2
    model = GameModel

    def encode(self, state: GameState) -> GameModel:
        return GameModel.model_validate(state, from_attributes=True)

    def decode(self, model: GameModel) -> GameState:
        cars = {
            agent: Car(car.team, self._physics(car.physics), car.boost, car.on_ground, car.touches)
            for agent, car in model.cars.items()
        }
        return GameState(self._physics(model.ball), cars, model.pads, model.last_touch)

    @staticmethod
    def _physics(model: PhysicsModel) -> Physics:
        return Physics(model.position, model.rotation)

    def migrate(self, data: Any, from_version: int) -> dict[str, Any] | None:
        return {**data, "last_touch": None} if from_version == 1 else None


game = GameCodec()


def make_game() -> GameState:
    def car(team: int) -> Car:
        physics = Physics([0.1, -2560.0, 17.0], np.eye(3))
        # Engines often give numpy numbers rather than Python ones.
        return Car(team, physics, np.float32(33.3), np.bool_(True), np.int64(2))

    return GameState(Physics([0, 1200, 93.15], np.eye(3)), {"blue-0": car(0), "orange-0": car(1)}, [0, 0, 3.2, 0], None)


def test_numpy_state_comes_back_identical() -> None:
    state = make_game()
    again = game.load(game.dump(state))
    # float32 -> Python float -> float32 loses nothing.
    np.testing.assert_array_equal(again.pads, state.pads, strict=True)
    for old, new in ((state.ball, again.ball), (state.cars["blue-0"].physics, again.cars["blue-0"].physics)):
        np.testing.assert_array_equal(new.position, old.position, strict=True)
        np.testing.assert_array_equal(new.rotation, old.rotation, strict=True)
    assert again.cars["orange-0"].boost == np.float32(33.3)


def plain_types(value: Any) -> set[type]:
    if isinstance(value, dict):
        return {dict}.union(*map(plain_types, value.values()))  # pyright: ignore[reportUnknownArgumentType, reportUnknownMemberType]
    if isinstance(value, list):
        return {list}.union(*map(plain_types, value))  # pyright: ignore[reportUnknownArgumentType]
    return {type(value)}


def test_numpy_state_becomes_plain_values_only() -> None:
    data = game.dump(make_game())
    assert plain_types(data) == {dict, list, float, int, bool, type(None)}
    assert data["ball"]["rotation"] == [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    assert game.load(json.loads(json.dumps(data))).last_touch is None


def test_numpy_data_does_not_follow_the_state() -> None:
    state = make_game()
    data = game.dump(state)
    state.ball.position += 100
    state.cars.pop("blue-0")
    assert data == game.dump(make_game())


def test_agents_can_come_and_go() -> None:
    state = make_game()
    state.cars["blue-1"] = state.cars.pop("orange-0")
    assert list(game.load(game.dump(state)).cars) == ["blue-0", "blue-1"]
    state.cars.clear()
    assert game.load(game.dump(state)).cars == {}


def test_every_mistake_in_an_edit_is_reported() -> None:
    data = game.dump(make_game())
    data["ball"]["position"] = [0.0, 0.0]
    data["cars"]["blue-0"]["boost"] = 101.0
    data["cars"]["orange-0"]["team"] = 2
    data["pads"].append(1.0)
    with pytest.raises(InvalidStateError) as error:
        game.load(data)
    assert [reason.split(": ")[0] for reason in error.value.reasons] == [
        "ball.position[2]",
        "cars.blue-0.boost",
        "cars.orange-0.team",
        "pads",
    ]


def test_rule_between_two_fields() -> None:
    data = game.dump(make_game()) | {"last_touch": "blue-7"}
    with pytest.raises(InvalidStateError) as error:
        game.load(data)
    assert error.value.reasons == ['"blue-7" has no car']


def test_old_recording_is_migrated() -> None:
    old = game.dump(make_game())
    del old["last_touch"]
    migrated = game.migrate(old, 1)
    assert migrated is not None and game.load(migrated).last_touch is None
    assert game.migrate(old, 0) is None


# --- A state that holds live physics objects, which only the engine can create ---


class World:
    def __init__(self) -> None:
        self.bodies: list[Body] = []


class Body:
    def __init__(self, world: World, x: float) -> None:
        self.world = world  # the body and the world hold each other
        self.x = x
        world.bodies.append(self)


class WorldModel(BaseModel):
    bodies: list[float]


class WorldCodec(StateCodec[World, WorldModel]):
    id = "world"
    version = 1
    model = WorldModel

    def encode(self, state: World) -> WorldModel:
        return WorldModel(bodies=[body.x for body in state.bodies])

    def decode(self, model: WorldModel) -> World:
        world = World()
        for x in model.bodies:
            Body(world, x)
        return world


def test_live_objects_are_rebuilt() -> None:
    world = World()
    Body(world, 1.0)
    Body(world, 2.0)
    again = WorldCodec().load(WorldCodec().dump(world))
    assert [body.x for body in again.bodies] == [1.0, 2.0]
    assert all(body.world is again for body in again.bodies)


# --- Dataclasses read as they are ---


class Phase(Enum):
    KICKOFF = "kickoff"
    PLAY = "play"


@dataclass(frozen=True)
class Point:
    x: float
    y: float


@dataclass
class Circle:
    radius: float
    kind: Literal["circle"] = "circle"


@dataclass
class Box:
    corners: tuple[Point, Point]
    kind: Literal["box"] = "box"


@dataclass
class Base:
    seed: int


ItemT = TypeVar("ItemT")


@dataclass
class Slot(Generic[ItemT]):
    item: ItemT


@dataclass
class Everything(Base):
    phase: Phase
    shapes: list[Annotated[Circle | Box, Field(discriminator="kind")]]
    grid: list[list[int]]
    by_team: dict[str, dict[str, list[Point]]]
    by_number: dict[int, str]
    target: Point | None
    slot: Slot[int]
    history: tuple[Point, ...] = ()
    notes: dict[str, str] = field(default_factory=dict[str, str])


everything = codec_from_dataclass(Everything, "everything")


def make_everything() -> Everything:
    return Everything(
        seed=2**63,
        phase=Phase.PLAY,
        shapes=[Circle(1.5), Box((Point(0, 0), Point(1, 1)))],
        grid=[[1, 2], [], [3]],
        by_team={"blue": {"path": [Point(1, 2)]}, "orange": {}},
        by_number={7: "seven"},
        target=None,
        slot=Slot(4),
        history=(Point(1, 1), Point(2, 2)),
        notes={"é/ü.x": "naïve 🚗"},
    )


def test_convoluted_dataclass_comes_back_identical() -> None:
    data = everything.dump(make_everything())
    assert everything.load(data) == make_everything()
    assert everything.load(json.loads(json.dumps(data))) == make_everything()
    assert data["phase"] == "play"
    assert data["shapes"][1] == {"corners": [{"x": 0.0, "y": 0.0}, {"x": 1.0, "y": 1.0}], "kind": "box"}


def test_mistakes_deep_in_a_dataclass_are_located() -> None:
    data = everything.dump(make_everything())
    data["by_team"]["blue"]["path"][0]["x"] = "one"
    data["shapes"][0]["radius"] = None
    data["phase"] = "over"
    with pytest.raises(InvalidStateError) as error:
        everything.load(data)
    assert [reason.split(": ")[0] for reason in error.value.reasons] == [
        "phase",
        "shapes[0].circle.radius",
        "by_team.blue.path[0].x",
    ]


@dataclass
class Numbers:
    values: list[float]


def test_nan_and_infinity_survive() -> None:
    numbers = codec_from_dataclass(Numbers, "numbers")
    values = numbers.load(numbers.dump(Numbers([math.nan, math.inf, -math.inf, -0.0, 5e-324]))).values
    assert math.isnan(values[0])
    assert values[1:] == [math.inf, -math.inf, 0.0, 5e-324]
    assert math.copysign(1, values[3]) == -1


def to_grid(value: Any) -> NDArray[np.float32]:
    return np.array(value, np.float32)


# A dataclass can hold arrays when its hints say how to read and write them.
Grid = Annotated[
    NDArray[np.float32],
    PlainValidator(to_grid, json_schema_input_type=list[list[float]]),
    PlainSerializer(to_python, return_type=list[list[float]]),
]


@dataclass
class Maze:
    walls: Grid


def test_array_in_a_dataclass() -> None:
    maze = codec_from_dataclass(Maze, "maze")
    walls = np.arange(6, dtype=np.float32).reshape(2, 3)
    data = maze.dump(Maze(walls))
    assert data == {"walls": [[0.0, 1.0, 2.0], [3.0, 4.0, 5.0]]}
    np.testing.assert_array_equal(maze.load(data).walls, walls, strict=True)
    assert maze.schema()["properties"]["walls"]["items"]["items"] == {"type": "number"}
    with pytest.raises(InvalidStateError, match="walls: "):
        maze.load({"walls": [[1.0], [1.0, 2.0]]})


class StrictModel(BaseModel):
    model_config = ConfigDict(strict=True)

    pair: tuple[float, float]
    phase: Phase
    point: Point


def test_model_can_be_strict() -> None:
    class StrictCodec(StateCodec[StrictModel, StrictModel]):
        id = "strict"
        version = 1
        model = StrictModel

        def encode(self, state: StrictModel) -> StrictModel:
            return state

        def decode(self, model: StrictModel) -> StrictModel:
            return model

    strict = StrictCodec()
    state = StrictModel(pair=(1.0, 2.0), phase=Phase.PLAY, point=Point(0.0, 0.0))
    data = strict.dump(state)
    assert strict.load(data) == state
    with pytest.raises(InvalidStateError, match=r"pair\[0\]: Input should be a valid number"):
        strict.load({**data, "pair": ["1", 2.0]})


@dataclass
class RawArray:
    grid: NDArray[np.float32]


def test_array_without_instructions_is_refused_at_once() -> None:
    with pytest.raises(TypeError, match="pydantic can't read RawArray"):
        codec_from_dataclass(RawArray, "a")
