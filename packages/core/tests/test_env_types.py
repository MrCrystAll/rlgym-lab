# pyright: reportIncompatibleMethodOverride=false
from types import SimpleNamespace
from typing import Any, Generic, TypedDict, TypeVar

import numpy as np
import pytest
from numpy.typing import NDArray
from rlgym.api import ActionParser, ObsBuilder, RewardFunction
from rlgym_lab.core.env_types import base_arguments, read_env_types
from rlgym_lab.core.formats import ACTION, ENGINE_ACTION, OBS, REWARD

T = TypeVar("T")


class Parts(TypedDict):
    speed: float
    touch: float


class Custom:
    pass


class Obs(ObsBuilder[str, list[float], Any, Any]):
    def build_obs(self, agents: Any, state: Any, shared_info: Any) -> dict[str, list[float]]: ...


class Parser(ActionParser[str, int, float, Any, Any]):
    def parse_actions(self, actions: dict[str, int], state: Any, shared_info: Any) -> dict[str, float]: ...


class Reward(RewardFunction[str, Any, float]):
    def get_rewards(self, *args: Any) -> dict[str, float]: ...


def read(obs: Any = Obs, parser: Any = Parser, reward: Any = Reward) -> dict[str, Any]:
    # The abstract methods don't matter here, so the classes are made without calling them.
    env: Any = SimpleNamespace(
        obs_builder=object.__new__(concrete(obs)),
        action_parser=object.__new__(concrete(parser)),
        reward_fn=object.__new__(concrete(reward)),
    )
    return read_env_types(env)


def concrete(kind: Any) -> Any:
    kind.__abstractmethods__ = frozenset()
    return kind


def test_types_of_the_methods() -> None:
    assert read() == {OBS: "list<float64>", ACTION: "int64", ENGINE_ACTION: "float64", REWARD: "float64"}


def test_reward_with_several_parts() -> None:
    class Several(RewardFunction[str, Any, Any]):
        def get_rewards(self, *args: Any) -> dict[str, Parts]: ...

    assert read(reward=Several)[REWARD] == {"speed": "float64", "touch": "float64"}


def test_types_of_the_class_when_the_method_has_none() -> None:
    class Untyped(RewardFunction[str, Any, float]):
        def get_rewards(self, agents, state, is_terminated, is_truncated, shared_info): ...  # type: ignore

    class UntypedParser(ActionParser[str, int, bool, Any, Any]):
        def parse_actions(self, actions, state, shared_info): ...  # type: ignore

    assert read(reward=Untyped)[REWARD] == "float64"
    found = read(parser=UntypedParser)
    assert (found[ACTION], found[ENGINE_ACTION]) == ("int64", "bool")


def test_types_given_to_a_generic_parent() -> None:
    class Scaled(RewardFunction[str, Any, T], Generic[T]):
        def get_rewards(self, *args: Any) -> dict[str, T]: ...

    class Named(Scaled[int]):
        pass

    assert base_arguments(Named, RewardFunction) == (str, Any, int)
    assert read(reward=Named)[REWARD] == "int64"
    assert REWARD not in read(reward=Scaled)


def test_name_that_only_type_checkers_have() -> None:
    class Hidden(RewardFunction[str, Any, float]):
        def get_rewards(self, *args: Any) -> "dict[AgentID, float]": ...  # type: ignore  # noqa: F821

    assert read(reward=Hidden)[REWARD] == "float64"  # from the class


@pytest.mark.parametrize("kind", [Any, Custom, NDArray[np.float32], set[int]])
def test_types_that_tell_nothing(kind: Any) -> None:
    class Unclear(ObsBuilder[str, Any, Any, Any]):
        def build_obs(self, agents: Any, state: Any, shared_info: Any) -> Any: ...

    Unclear.build_obs.__annotations__["return"] = dict[str, kind]
    assert OBS not in read(obs=Unclear)


def test_no_type_at_all() -> None:
    class Bare(RewardFunction):  # type: ignore
        def get_rewards(self, *args): ...  # type: ignore

    assert base_arguments(Bare, RewardFunction) == ()
    assert REWARD not in read(reward=Bare)
