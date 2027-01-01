"""set_state and alter_state, in this process and with a fake connection."""

from dataclasses import dataclass, field
from typing import Any, cast

import pytest
from rlgym.api import RLGym
from rlgym_lab.core.codec import codec_from_dataclass, merge_patch
from rlgym_lab.core.connection import EnvConnection
from rlgym_lab.core.env_process import EnvRunner
from rlgym_lab.core.lab_env import LabEnv
from rlgym_lab.core.messages import Message, MessageWriter


@dataclass
class State:
    cars: dict[str, float] = field(default_factory=lambda: {"a": 0.0, "b": 0.0})
    path: list[int] = field(default_factory=lambda: [1, 2, 3])
    goal: float | None = 3.0


class Parts:
    """Every component of the env, in one object. The engine limits positions to 100."""

    max_num_agents = 4
    config: dict[str, Any] = {}

    def __init__(self) -> None:
        self.state = State()
        self.calls: list[str] = []
        self.steps = 0

    @property
    def agents(self) -> list[str]:
        return list(self.state.cars)

    def create_base_state(self) -> State:
        return State()

    def set_state(self, state: State, shared_info: Any) -> State:
        if state.cars.get("a") == 13.0:
            raise RuntimeError("the engine is broken")
        # The same object changes, as in many engines.
        self.state.cars = {agent: min(x, 100.0) for agent, x in state.cars.items()}
        self.state.path, self.state.goal = state.path, state.goal
        return self.state

    def step(self, actions: dict[str, float], shared_info: Any) -> State:
        for agent, action in actions.items():
            self.state.cars[agent] += action
        return self.state

    def apply(self, state: State, shared_info: Any) -> None:
        pass

    def reset(self, *_: Any) -> None:
        self.steps = 0

    def get_obs_space(self, agent: str) -> int:
        return 1

    def get_action_space(self, agent: str) -> int:
        return 1

    def build_obs(self, agents: list[str], state: State, shared_info: Any) -> dict[str, float]:
        self.calls.append("build_obs")
        return {agent: state.cars[agent] for agent in agents}

    def parse_actions(self, actions: Any, state: State, shared_info: Any) -> Any:
        return actions

    def is_done(self, agents: list[str], state: State, shared_info: Any) -> dict[str, bool]:
        return {agent: state.cars[agent] == 50.0 for agent in agents}

    def get_rewards(self, agents: list[str], *_: Any) -> dict[str, float]:
        return dict.fromkeys(agents, 0.0)

    def close(self) -> None:
        pass


class FakeConnection:
    def __init__(self) -> None:
        self.waiting: list[Message] = []
        self.answer: Any = None
        self.runner: EnvRunner | None = None

    def receive(self, timeout: float) -> Message | None:
        if self.waiting:
            return self.waiting.pop()
        assert self.runner is not None
        self.runner.stop()
        return None

    def reply(self, command: Message, result: Any) -> None:
        self.answer = result

    def fail(self, command: Message, code: str, message: str) -> None:
        self.answer = f"{code}: {message}"


class Sandbox:
    def __init__(self, codec: bool = True) -> None:
        self.parts = Parts()
        parts: Any = self.parts
        self.seen: list[dict[str, float]] = []
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.codec = codec_from_dataclass(State, "test/state") if codec else None
        user_env: RLGym[Any, Any, Any, Any, Any, Any, Any, Any] = RLGym(parts, parts, parts, parts, parts, parts)
        user_env.reset()
        self.env = LabEnv(user_env, lambda kind, payload: self.events.append((kind, payload)), codec=self.codec)

        def choose_actions(obs: dict[Any, Any]) -> dict[Any, Any]:
            self.seen.append(obs)
            return dict.fromkeys(obs, 1.0)

        self._choose_actions = choose_actions
        self._connection = FakeConnection()
        self._runner = EnvRunner(self.env, cast(EnvConnection, self._connection), choose_actions, self.codec)

    def command(self, name: str, **arguments: Any) -> Any:
        """Send a command and return its result, or its error as text."""
        self._runner._stopped.clear()  # pyright: ignore[reportPrivateUsage]
        self._connection.runner = self._runner
        frames = MessageWriter("s-1", 0).write(name, arguments)[1]
        self._connection.waiting.append(Message.read(frames))
        self._runner.run()
        return self._connection.answer

    def kinds(self) -> list[str]:
        return [kind for kind, _ in self.events]


@pytest.fixture
def sandbox() -> Sandbox:
    sandbox = Sandbox()
    sandbox.command("reset")
    return sandbox


def test_set_state_starts_a_linked_episode(sandbox: Sandbox) -> None:
    sandbox.command("step", n=2)
    sandbox.events.clear()
    result = sandbox.command("set_state", patch={"cars": {"a": 500.0}})
    assert result == {
        "episode": 1,
        "t": 0,
        "running": True,
        "playing": False,
        "state": {"cars": {"a": 100.0, "b": 2.0}, "path": [1, 2, 3], "goal": 3.0},  # what the engine applied
    }
    assert sandbox.kinds() == ["episode_end", "episode_start", "step"]
    assert sandbox.events[1][1]["continues_from"] == {"episode": 0, "t": 2}
    sandbox.command("step")
    assert sandbox.seen[-1] == {"a": 100.0, "b": 2.0}  # the agents act on the new state


def test_alter_state_keeps_the_episode(sandbox: Sandbox) -> None:
    sandbox.command("step", n=2)
    sandbox.events.clear()
    sandbox.parts.calls.clear()
    result = sandbox.command("alter_state", patch={"cars": {"a": 500.0}})
    assert (result["episode"], result["t"], result["state"]["cars"]) == (0, 2, {"a": 100.0, "b": 2.0})
    assert sandbox.events == [] and sandbox.parts.calls == []
    sandbox.command("step")
    assert sandbox.seen[-1] == {"a": 2.0, "b": 2.0}  # the obs that was recorded
    assert sandbox.parts.state.cars == {"a": 101.0, "b": 3.0}
    assert sandbox.kinds() == ["step"]


def test_a_whole_state_replaces_everything(sandbox: Sandbox) -> None:
    state: dict[str, Any] = {"cars": {"c": 1.0}, "path": [], "goal": None}
    assert sandbox.command("set_state", state=state)["state"] == state
    assert sandbox.events[-2][1]["agents"] == ["c"]


def test_set_state_can_add_and_remove_agents(sandbox: Sandbox) -> None:
    result = sandbox.command("set_state", patch={"cars": {"a": None, "c": 4.0}})
    assert result["state"]["cars"] == {"b": 0.0, "c": 4.0}


def test_alter_state_can_not_change_the_agents(sandbox: Sandbox) -> None:
    sandbox.command("step")
    sandbox.events.clear()
    answer = sandbox.command("alter_state", patch={"cars": {"b": None, "a": 9.0}})
    assert answer == "invalid_state: alter_state can't add or remove agents, only set_state can"
    assert sandbox.parts.state.cars == {"a": 1.0, "b": 1.0}  # as before
    assert sandbox.command("step")["t"] == 2


@pytest.mark.parametrize("name", ["set_state", "alter_state"])
@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ({}, "invalid_argument: give either state or patch"),
        ({"state": {}, "patch": {}}, "invalid_argument: give either"),
        ({"patch": [1]}, "invalid_argument: state and patch are objects"),
        ({"patch": {"carz": {}}}, "invalid_state: carz"),
        ({"patch": {"cars": {"a": "fast"}}}, "invalid_state: cars.a"),
        ({"patch": {"cars": {"a": 13.0}}}, "env_error: RuntimeError: the engine is broken"),
    ],
)
def test_refused(sandbox: Sandbox, name: str, arguments: dict[str, Any], expected: str) -> None:
    sandbox.events.clear()
    assert str(sandbox.command(name, **arguments)).startswith(expected)
    assert sandbox.events == [] and sandbox.parts.state == State()
    assert sandbox.command("step")["t"] == 1


def test_between_episodes(sandbox: Sandbox) -> None:
    sandbox.command("alter_state", patch={"cars": {"a": 49.0, "b": 49.0}})
    assert sandbox.command("step")["running"] is False
    nothing = "no_episode: no episode is running, so there is nothing to alter"
    assert sandbox.command("alter_state", patch={}) == nothing
    with pytest.raises(RuntimeError, match="no episode"):
        sandbox.env.alter_state(State())
    assert sandbox.command("set_state", patch={"cars": {"a": 1.0}})["episode"] == 1


def test_before_the_first_episode() -> None:
    sandbox = Sandbox()
    assert str(sandbox.command("alter_state", patch={})).startswith("no_episode")
    assert sandbox.command("set_state", patch={"cars": {"a": 1.0}})["episode"] == 0


def test_without_a_codec() -> None:
    sandbox = Sandbox(codec=False)
    sandbox.command("reset")
    for name in ("set_state", "alter_state"):
        assert str(sandbox.command(name, patch={})).startswith("no_codec: this env has no adapter")


@pytest.mark.parametrize(
    ("data", "patch", "expected"),
    [  # from the appendix of RFC 7386
        ({"a": "b"}, {"a": "c"}, {"a": "c"}),
        ({"a": "b"}, {"b": "c"}, {"a": "b", "b": "c"}),
        ({"a": "b", "b": "c"}, {"a": None}, {"b": "c"}),
        ({"a": ["b"]}, {"a": "c"}, {"a": "c"}),
        ({"a": {"b": "c"}}, {"a": {"b": "d", "c": None}}, {"a": {"b": "d"}}),
        ({"a": [{"b": "c"}]}, {"a": [1]}, {"a": [1]}),
        ({"e": None}, {"a": 1}, {"e": None, "a": 1}),
        ([1, 2], {"a": "b", "c": None}, {"a": "b"}),
        ({}, {"a": {"bb": {"ccc": None}}}, {"a": {"bb": {}}}),
        ({"a": "foo"}, "bar", "bar"),
    ],
)
def test_merge_patch(data: Any, patch: Any, expected: Any) -> None:
    before = repr(data)
    assert merge_patch(data, patch) == expected
    assert repr(data) == before
