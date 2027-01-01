import json
from dataclasses import dataclass
from importlib.metadata import version
from typing import Any

import pytest
from rlgym.api import RLGym
from rlgym_lab.core.codec import codec_from_dataclass
from rlgym_lab.core.hello import describe_env
from rlgym_lab.core.lab_env import LabEnv
from rlgym_lab.core.messages import pack, unpack


@dataclass
class State:
    x: float


class Component:
    """Stands for every component: only what hello reads is here."""

    max_num_agents = 2
    agents = [0, ("orange", 0)]

    def get_obs_space(self, agent: Any) -> Any:
        return ("real", 4 if agent == 0 else 6)

    def get_action_space(self, agent: Any) -> Any:
        return "discrete", 2

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)

        def nothing(*_: Any) -> None:
            pass

        return nothing


def make_env(component: Any, renderer: Any = None) -> LabEnv[Any, Any, Any, Any, Any, Any, Any, Any]:
    env: Any = RLGym(component, component, component, component, component, None, None, None, renderer)
    return LabEnv(env, lambda kind, payload: None)


def test_hello() -> None:
    hello = describe_env(make_env(Component(), Component()), codec_from_dataclass(State, "test/state", 3), "rlgym-lab")
    assert hello == {
        "rlgym_lab": version("rlgym-lab"),
        "rlgym": hello["rlgym"],
        "adapter": {"name": "rlgym-lab", "version": version("rlgym-lab")},
        "state_codec": "test/state@3",
        "agents": ["0", "('orange', 0)"],
        "spaces": {
            "obs": {"0": ["real", 4], "('orange', 0)": ["real", 6]},
            "action": {"0": ["discrete", 2], "('orange', 0)": ["discrete", 2]},
        },
        "capabilities": ["env.multi_agent", "env.state_codec@3", "env.renderer"],
        "converters": [],
    }
    assert hello["rlgym"].startswith("2.")
    assert unpack(pack(hello)) == json.loads(json.dumps(hello)) == hello


def test_env_with_little_to_say(caplog: pytest.LogCaptureFixture) -> None:
    class Small(Component):
        max_num_agents = 1

        def get_obs_space(self, agent: Any) -> Any:
            return Component()

        def get_action_space(self, agent: Any) -> Any:
            raise NotImplementedError("later")

    hello = describe_env(make_env(Small()))
    assert hello["adapter"] is hello["state_codec"] is None
    assert hello["capabilities"] == []
    nothing = {"0": None, "('orange', 0)": None}
    assert hello["spaces"] == {"obs": nothing, "action": nothing}
    obs, action = (record.message for record in caplog.records)
    assert "observation space can't be recorded" in obs and "Component is not a plain value" in obs
    assert action == "the action space can't be recorded, null is stored: NotImplementedError: later"
