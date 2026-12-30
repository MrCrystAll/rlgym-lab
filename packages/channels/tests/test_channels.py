import copy
import pkgutil
from dataclasses import dataclass
from typing import Any

import numpy as np
import pytest
from rlgym.api import ActionParser, DoneCondition, ObsBuilder, RewardFunction, RLGym, StateMutator, TransitionEngine
from rlgym_lab.core.codec import codec_from_dataclass
from rlgym_lab.core.discovery import discover_plugins
from rlgym_lab.core.lab_env import LabEnv
from rlgym_lab.core.observer import Observer

BLUE, ORANGE = 0, ("orange", 0)  # ids that aren't text, which RLGym allows


@dataclass
class State:
    ball: float


class Engine(TransitionEngine[Any, State, Any]):
    def __init__(self) -> None:
        self.ball = State(0.0)
        self.present: list[Any] = [BLUE, ORANGE]

    @property
    def agents(self) -> list[Any]:
        return list(self.present)

    @property
    def max_num_agents(self) -> int:
        return 2

    @property
    def state(self) -> State:
        return self.ball

    def step(self, actions: dict[Any, Any], shared_info: dict[str, Any]) -> State:
        self.ball.ball += 1
        return self.ball

    def create_base_state(self) -> State:
        self.ball = State(0.0)
        return self.ball

    def set_state(self, desired_state: State, shared_info: dict[str, Any]) -> State:
        self.ball = desired_state
        return self.ball

    @property
    def config(self) -> dict[str, Any]:
        return {}

    @config.setter
    def config(self, value: dict[str, Any]) -> None:
        pass

    def close(self) -> None:
        pass


class Mutator(StateMutator[State]):
    def apply(self, state: State, shared_info: dict[str, Any]) -> None:
        pass


class Obs(ObsBuilder[Any, Any, State, Any]):
    def get_obs_space(self, agent: Any) -> Any:
        return None

    def reset(self, agents: list[Any], initial_state: State, shared_info: dict[str, Any]) -> None:
        pass

    def build_obs(self, agents: list[Any], state: State, shared_info: dict[str, Any]) -> dict[Any, Any]:
        return {agent: np.full(3, state.ball, np.float32) for agent in agents}


class Parser(ActionParser[Any, Any, Any, State, Any]):
    def get_action_space(self, agent: Any) -> Any:
        return None

    def reset(self, agents: list[Any], initial_state: State, shared_info: dict[str, Any]) -> None:
        pass

    def parse_actions(self, actions: dict[Any, Any], state: State, shared_info: dict[str, Any]) -> dict[Any, Any]:
        return {agent: action / 2 for agent, action in actions.items()}


class Reward(RewardFunction[Any, State, Any]):
    """Logs its parts as Void-Logging does, and only for blue."""

    def reset(self, agents: list[Any], initial_state: State, shared_info: dict[str, Any]) -> None:
        shared_info.setdefault("Rewards", {})

    def get_rewards(
        self,
        agents: list[Any],
        state: State,
        is_terminated: dict[Any, bool],
        is_truncated: dict[Any, bool],
        shared_info: dict[str, Any],
    ) -> dict[Any, Any]:
        shared_info["Rewards"][BLUE] = {"Touch": np.float32(0.5), f"Touch/{int(state.ball)}": 1}
        return dict.fromkeys(agents, 1.5)


class Never(DoneCondition[Any, State]):
    def reset(self, agents: list[Any], initial_state: State, shared_info: dict[str, Any]) -> None:
        pass

    def is_done(self, agents: list[Any], state: State, shared_info: dict[str, Any]) -> dict[Any, bool]:
        return dict.fromkeys(agents, False)


def make_env() -> RLGym[Any, Any, Any, Any, Any, State, Any, Any]:
    return RLGym(Mutator(), Obs(), Parser(), Reward(), Engine(), Never())


def load_channels() -> dict[str, Observer]:
    """Load them from the manifest, as the env process will."""
    (plugin,) = [plugin for plugin in discover_plugins() if plugin.id == "channels"]
    assert plugin.manifest is not None and plugin.reasons == []
    return {observer.id: pkgutil.resolve_name(observer.entry)() for observer in plugin.manifest.observers}


class Lab:
    def __init__(self, env: RLGym[Any, Any, Any, Any, Any, State, Any, Any], codec: bool = True) -> None:
        self.events: list[tuple[str, Any]] = []
        self.env = LabEnv(
            env, self.receive, load_channels(), codec_from_dataclass(State, "test/state") if codec else None
        )

    def receive(self, kind: str, payload: dict[str, Any]) -> None:
        self.events.append((kind, copy.deepcopy(payload)))

    def of_kind(self, kind: str) -> list[Any]:
        return [payload for name, payload in self.events if name == kind]

    @property
    def last(self) -> dict[str, Any]:
        return self.of_kind("step")[-1]["channels"]


def test_step_zero() -> None:
    lab = Lab(make_env())
    lab.env.reset()
    obs = lab.last.pop("core.obs")["agents"]
    assert list(obs) == ["0", "('orange', 0)"]
    assert obs["0"].dtype == np.float32 and obs["0"].tolist() == [0, 0, 0]
    nothing = {"0": None, "('orange', 0)": None}
    assert {name: values for name, values in lab.last.items() if name != "core.obs"} == {
        "core.state": {"global": {"state": {"ball": 0.0}}},
        "core.actions": {"agents": dict.fromkeys(nothing, {"action": None, "engine_action": None})},
        "core.rewards": {"agents": nothing},
        "core.done": {"agents": dict.fromkeys(nothing, {"terminated": None, "truncated": None})},
        "core.reward_components": {"agents": nothing},
        "core.shared_info": {"global": {"Rewards": {}}},
    }


def test_step() -> None:
    lab = Lab(make_env())
    lab.env.reset()
    lab.env.step({BLUE: 4, ORANGE: 2})
    assert {name: values for name, values in lab.last.items() if name != "core.obs"} == {
        "core.state": {"global": {"state": {"ball": 1.0}}},
        "core.actions": {
            "agents": {
                "0": {"action": 4, "engine_action": 2.0},
                "('orange', 0)": {"action": 2, "engine_action": 1.0},
            }
        },
        "core.rewards": {"agents": {"0": 1.5, "('orange', 0)": 1.5}},
        "core.done": {
            "agents": dict.fromkeys(("0", "('orange', 0)"), {"terminated": False, "truncated": False}),
        },
        "core.reward_components": {"agents": {"0": {"Touch": 0.5, "Touch/1": 1.0}, "('orange', 0)": {}}},
        "core.shared_info": {"global": {"Rewards": {"0": {"Touch": 0.5, "Touch/1": 1}}}},
    }
    # The obs go with the state of the same step.
    assert lab.last["core.obs"]["agents"]["0"].tolist() == [1, 1, 1]


def test_formats(caplog: pytest.LogCaptureFixture) -> None:
    lab = Lab(make_env())
    for _ in range(2):
        lab.env.reset()
        for _ in range(3):
            lab.env.step({BLUE: 4, ORANGE: 2})
    first, second = lab.of_kind("channels")
    assert list(first) == list(second)
    assert first["core.done"] == second["core.done"]  # known from its types, before the first step
    assert second == {
        "core.state": {"global": {"state": "codec:test/state@1"}},
        "core.obs": {"agents": "nd:float32[3]"},
        "core.actions": {"agents": {"action": "int64", "engine_action": "float64"}},
        "core.rewards": {"agents": "float64"},
        "core.done": {"agents": {"terminated": "bool", "truncated": "bool"}},
        "core.reward_components": {"agents": "map<str,float64>"},
        "core.shared_info": {"global": "map<str,any>"},
    }
    assert caplog.records == []


class TypedReward(Reward):
    """Declares float, but may give something else, as Python allows."""

    value: Any = 1

    def get_rewards(self, agents: list[Any], *args: Any) -> dict[Any, float]:  # pyright: ignore
        return {agent: self.value for agent in agents}


def announced_rewards(reward: Any) -> list[Any]:
    env = make_env()
    env.reward_fn = reward
    lab = Lab(env)
    lab.env.reset()
    for _ in range(2):
        lab.env.step({BLUE: 4, ORANGE: 2})
    return [formats["core.rewards"]["agents"] for formats in lab.of_kind("channels")]


def test_types_of_the_env_come_first(caplog: pytest.LogCaptureFixture) -> None:
    # The values are all 1: they would say int64, and only from t = 1.
    assert announced_rewards(TypedReward()) == ["float64", "float64"]
    assert caplog.records == []


def test_values_win_over_wrong_types(caplog: pytest.LogCaptureFixture) -> None:
    reward = TypedReward()
    reward.value = "good"
    assert announced_rewards(reward) == ["float64", "str"]
    (record,) = caplog.records
    assert record.message == (
        "core.rewards: the types of the env say {'agents': 'float64'}, but its values are {'agents': 'str'}"
    )


def test_env_without_codec_or_reward_components() -> None:
    env = make_env()
    env.reward_fn.get_rewards = lambda agents, *_: dict.fromkeys(agents, 0.0)  # pyright: ignore
    env.reward_fn.reset = lambda *_: None  # pyright: ignore
    lab = Lab(env, codec=False)
    lab.env.reset()
    lab.env.step({BLUE: 4, ORANGE: 2})
    present = {"core.obs", "core.actions", "core.rewards", "core.done", "core.shared_info"}
    assert set(lab.last) == set(lab.of_kind("channels")[-1]) == present
    assert lab.of_kind("probe_disabled") == []


def test_parts_of_the_last_episode_are_not_kept() -> None:
    lab = Lab(make_env())
    lab.env.reset()
    lab.env.step({BLUE: 4, ORANGE: 2})
    lab.env.reset()
    assert lab.last["core.reward_components"]["agents"] == {"0": None, "('orange', 0)": None}


def test_agents_that_come_and_go() -> None:
    env = make_env()
    engine: Any = env.transition_engine
    lab = Lab(env)
    lab.env.reset()
    engine.present = [BLUE, "new"]
    lab.env.step({BLUE: 4, ORANGE: 2})
    assert lab.last["core.actions"]["agents"] == {
        "0": {"action": 4, "engine_action": 2.0},
        "new": {"action": None, "engine_action": None},
    }
    assert lab.of_kind("probe_disabled") == []


def test_shared_info_that_can_not_be_saved(caplog: pytest.LogCaptureFixture) -> None:
    env = make_env()
    lab = Lab(env)
    lab.env.reset()
    env.shared_info["good"] = (1, 2)
    env.shared_info["engine"] = env.transition_engine
    env.shared_info["Metrics"] = {"speed": 3.0, "ids": {1}, 42: "x"}
    for _ in range(2):
        lab.env.step({BLUE: 4, ORANGE: 2})
        info = lab.last["core.shared_info"]["global"]
        assert info["good"] == [1, 2] and info["Metrics"] == {"speed": 3.0} and "engine" not in info
    messages = [record.message for record in caplog.records]
    assert len(messages) == 3
    assert "Metrics/ids is not recorded, because set is not a plain value" in messages[1]
    assert "Metrics/42 is not recorded, because its key is not text" in messages[2]
