from dataclasses import dataclass
from enum import Enum
from typing import Any

import pytest
from rlgym_lab.core.agent_names import AgentNames


class Car:
    """An id that is only hashable."""


class Broken:
    def __str__(self) -> str:
        raise RuntimeError("no text")


class Silent:
    def __str__(self) -> str:
        return " "


@dataclass(frozen=True)
class Player:
    team: str
    number: int


@dataclass(frozen=True)
class Driver:
    car: Car


class Team(Enum):
    BLUE = 0


@pytest.mark.parametrize(
    ("agent", "name"),
    [
        ("blue-0", "blue-0"),
        (3, "3"),
        (("blue", 0), "('blue', 0)"),
        (Player("blue", 0), "Player(team='blue', number=0)"),
        (Team.BLUE, "Team.BLUE"),
        (None, "None"),
    ],
)
def test_ids_with_their_own_text(agent: Any, name: str) -> None:
    assert AgentNames().key(agent) == name


@pytest.mark.parametrize(
    "make", [Car, Broken, Silent, lambda: ("blue", Car()), lambda: Driver(Car()), lambda: lambda: 0]
)
def test_ids_without_usable_text_are_numbered(make: Any) -> None:
    names, agents = AgentNames(), [make(), make(), make()]
    values = {agent: number for number, agent in enumerate(agents)}
    named = names.by_key(values)
    assert named == {"agent-0": 0, "agent-1": 1, "agent-2": 2}
    assert names.by_id(named) == values  # the env gets its own objects back
    assert names.id("agent-1") is agents[1]
    assert names.key(agents[2]) == "agent-2"  # the names stay


def test_names_are_never_shared() -> None:
    names = AgentNames()
    agents: list[Any] = ["agent-0", Car(), Car(), 1, "1", "1-2"]
    assert [names.key(agent) for agent in agents] == ["agent-0", "agent-1", "agent-2", "1", "1-2", "1-2-2"]
    assert [names.id(names.key(agent)) for agent in agents] == agents


def test_unknown_name() -> None:
    with pytest.raises(KeyError):
        AgentNames().id("nobody")
