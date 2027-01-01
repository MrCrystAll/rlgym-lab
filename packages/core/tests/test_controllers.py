"""What controllers change inside a step, and what core.control records of it."""

from dataclasses import dataclass
from typing import Any, cast

import numpy as np
import pytest
from rlgym.api import RLGym
from rlgym_lab.core.codec import InvalidStateError, StateCodec, codec_from_dataclass
from rlgym_lab.core.controller import Controller, HookContext, LoadedController
from rlgym_lab.core.lab_env import LabEnv
from rlgym_lab.core.observer import Collected, Observer, StepContext

A, B = ("blue", 0), ("orange", 0)  # ids that aren't text
a, b = str(A), str(B)


@dataclass
class State:
    x: dict[str, float]


class Parts:
    """Every component of the env, in one object, except the condition of truncation."""

    max_num_agents = 2
    config: dict[str, Any] = {}

    def __init__(self) -> None:
        self.agents = [A, B]
        self.received: dict[str, Any] = {}

    def create_base_state(self) -> State:
        self.state = State({a: 0.0, b: 0.0})
        return self.state

    def apply(self, state: State, shared_info: Any) -> None:
        state.x = {a: 1.0, b: 1.0}

    def set_state(self, *args: Any) -> Any:
        if len(args) == 3:  # the shared info provider
            return args[2]
        self.state = args[0]
        self.agents = [agent for agent in (A, B) if str(agent) in self.state.x]
        return self.state

    def create(self, shared_info: Any) -> dict[str, Any]:
        return {"made": "create"}

    def step(self, *args: Any) -> Any:
        if len(args) == 3:  # the shared info provider
            return {"made": "step"}
        self.received = args[0]
        for agent, action in args[0].items():
            self.state.x[str(agent)] += float(action[0])
        return self.state

    def reset(self, *_: Any) -> None:
        pass

    def get_obs_space(self, agent: Any) -> int:
        return 1

    def get_action_space(self, agent: Any) -> int:
        return 1

    def build_obs(self, agents: list[Any], state: State, shared_info: Any) -> dict[Any, Any]:
        return {agent: np.array([state.x[str(agent)]]) for agent in agents}

    def parse_actions(self, actions: dict[Any, int], state: State, shared_info: Any) -> dict[Any, Any]:
        return {agent: np.array([action * 2.0]) for agent, action in actions.items()}

    def is_done(self, agents: list[Any], state: State, shared_info: Any) -> dict[Any, bool]:
        return dict.fromkeys(agents, False)

    def get_rewards(self, agents: list[Any], state: State, *_: Any) -> dict[Any, float]:
        return {agent: state.x[str(agent)] for agent in agents}

    def render(self, state: State, shared_info: Any) -> None:
        self.received = {"rendered": state}

    def close(self) -> None:
        pass


class Truncation:
    def reset(self, *_: Any) -> None:
        pass

    def is_done(self, agents: list[Any], *_: Any) -> dict[Any, bool]:
        return dict.fromkeys(agents, False)


class Recorder(Observer):
    def __init__(self) -> None:
        self.steps: list[StepContext] = []

    def collect(self, step: StepContext) -> Collected[Any, Any] | None:
        self.steps.append(step)
        return None


CODEC: StateCodec[Any, Any] = codec_from_dataclass(State, "test/state")


class Lab:
    def __init__(
        self,
        *controllers: Controller | LoadedController,
        codec: StateCodec[Any, Any] | None = CODEC,
    ) -> None:
        self.parts: Any = Parts()
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.recorder = Recorder()
        p = self.parts
        env: RLGym[Any, Any, Any, Any, Any, Any, Any, Any] = RLGym(p, p, p, p, p, p, Truncation(), p, p)  # pyright: ignore[reportArgumentType]
        loaded = [item if isinstance(item, LoadedController) else LoadedController(item) for item in controllers]
        self.env = LabEnv(
            env,
            lambda kind, payload: self.events.append((kind, payload)),
            {"all": self.recorder},
            codec,
            controllers={f"c{number}": item for number, item in enumerate(loaded)},
        )

    def step(self, action: int = 1) -> Any:
        return self.env.step({A: action, B: action})

    @property
    def last(self) -> StepContext:
        return self.recorder.steps[-1]

    @property
    def turned_off(self) -> list[dict[str, Any]]:
        return [payload for kind, payload in self.events if kind == "probe_disabled"]


def same(value: Any) -> Any:
    """Arrays as lists, to compare them."""
    if type(value) is dict:
        return {key: same(item) for key, item in cast(dict[Any, Any], value).items()}
    return cast(Any, value).tolist() if type(value) is np.ndarray else value


def test_nothing_is_recorded_without_changes() -> None:
    lab = Lab(Controller())
    lab.env.reset()
    lab.step()
    assert [step.control for step in lab.recorder.steps] == [None, None]


def test_engine_actions_of_one_agent() -> None:
    class Human(Controller):
        def on_engine_actions(self, ctx: HookContext, engine_actions: dict[str, Any]) -> Any:
            assert ctx.agents == [b] and same(engine_actions) == {a: [2.0], b: [2.0]}
            return {b: np.array([5.0])}

    lab = Lab(LoadedController(Human(), [b]))
    lab.env.reset()
    lab.step()
    assert same(lab.parts.received) == {A: [2.0], B: [5.0]}  # with the env's own ids
    assert lab.last.actions == {a: 1, b: 1}
    assert same(lab.last.engine_actions) == {a: [2.0], b: [5.0]}
    assert same(lab.last.control) == {
        "agents": {b: {"engine_action": {"original": [2.0], "final": [5.0], "by": ["c0"]}}},
        "global": {},
    }


def test_actions_change_before_the_parser() -> None:
    class Opposite(Controller):
        def on_actions(self, ctx: HookContext, actions: dict[str, Any]) -> Any:
            return {agent: -action for agent, action in actions.items()}

    lab = Lab(Opposite())
    lab.env.reset()
    lab.step()
    assert same(lab.parts.received) == {A: [-2.0], B: [-2.0]}
    assert lab.last.actions == {a: 1, b: 1}  # what the policy chose
    assert lab.last.control is not None
    assert lab.last.control["agents"][a] == {"action": {"original": 1, "final": -1, "by": ["c0"]}}


def test_controllers_are_chained() -> None:
    seen: list[Any] = []

    class Add(Controller):
        def __init__(self, amount: float) -> None:
            self.amount = amount

        def on_rewards(self, ctx: HookContext, rewards: dict[str, Any]) -> Any:
            seen.append((rewards[a], ctx.original[a]))
            return {a: rewards[a] + self.amount}

    lab = Lab(Add(10), Controller(), Add(100))
    lab.env.reset()
    rewards = lab.step()[1]
    assert rewards == {A: 113.0, B: 3.0}
    assert seen == [(3.0, 3.0), (13.0, 3.0)]
    assert lab.last.control is not None
    assert lab.last.control["agents"] == {a: {"reward": {"original": 3.0, "final": 113.0, "by": ["c0", "c2"]}}}


def test_obs_done_and_shared_info() -> None:
    class Many(Controller):
        def on_obs(self, ctx: HookContext, obs: dict[str, Any]) -> Any:
            return {a: obs[a] + 0.5}

        def on_done(self, ctx: HookContext, done: dict[str, bool]) -> Any:
            return {b: True} if ctx.component == "truncation_cond" and ctx.t else None

        def on_shared_info(self, ctx: HookContext, shared_info: dict[str, Any]) -> Any:
            return {**shared_info, "extra": ctx.method}

    lab = Lab(Many())
    assert same(lab.env.reset()) == {A: [1.5], B: [1.0]}
    assert lab.last.control is not None
    assert lab.last.control["global"]["shared_info"] == {
        "original": {"made": "create"},
        "final": {"made": "create", "extra": "set_state"},
        "by": ["c0"],
    }
    obs, _, terminated, truncated = lab.step()
    assert (same(obs)[A], terminated[B], truncated) == ([3.5], False, {A: False, B: True})
    assert lab.env.shared_info == {"made": "step", "extra": "step"}
    assert set(lab.last.control["agents"]) == {a, b}
    assert lab.last.control["agents"][b] == {"truncated": {"original": False, "final": True, "by": ["c0"]}}


@pytest.mark.parametrize("new", [True, False])
def test_reset_state(new: bool) -> None:
    class Start(Controller):
        def on_reset_state(self, ctx: HookContext, state: State) -> Any:
            if new:
                return State({**state.x, a: 7.0})
            state.x[a] = 7.0
            return state

    lab = Lab(Start())
    assert same(lab.env.reset()) == {A: [7.0], B: [1.0]}
    assert lab.env.state.x[a] == 7.0
    assert lab.last.control is not None
    assert lab.last.control["global"] == {
        "reset_state": {"original": {"x": {a: 1.0, b: 1.0}}, "final": {"x": {a: 7.0, b: 1.0}}, "by": ["c0"]}
    }
    # A jump doesn't use the state mutator.
    lab.env.set_state(State({a: 2.0, b: 2.0}))
    assert lab.env.state.x[a] == 2.0 and lab.last.control is None


def test_before_and_after_any_method() -> None:
    calls: list[str] = []

    class General(Controller):
        def before(self, ctx: HookContext, args: dict[str, Any]) -> Any:
            calls.append(f"{ctx.component}.{ctx.method}({', '.join(args)})")
            if ctx.method == "get_rewards":
                assert args["agents"] == [a, b]
                # Only what this component sees changes, not the simulation.
                return {"state": State({a: 50.0, b: 60.0}), "is_terminated": {a: True}}
            return None

        def after(self, ctx: HookContext, args: dict[str, Any], result: Any) -> Any:
            return {b: 0.0} if ctx.method == "get_rewards" else None

    lab = Lab(General())
    lab.env.reset()
    calls.clear()
    _, rewards, terminated, _ = lab.step()
    assert calls == [
        "action_parser.parse_actions(actions, state, shared_info)",
        "transition_engine.step(actions, shared_info)",
        "shared_info_provider.step(agents, state, shared_info)",
        "obs_builder.build_obs(agents, state, shared_info)",
        "termination_cond.is_done(agents, state, shared_info)",
        "truncation_cond.is_done(agents, state, shared_info)",
        "reward_fn.get_rewards(agents, state, is_terminated, is_truncated, shared_info)",
    ]
    assert rewards == {A: 50.0, B: 0.0} and terminated == {A: False, B: False}
    assert lab.env.state.x == {a: 3.0, b: 3.0}
    assert lab.last.control == {
        "agents": {
            a: {"reward_fn.get_rewards.is_terminated": {"original": False, "final": True, "by": ["c0"]}},
            b: {"reward": {"original": 60.0, "final": 0.0, "by": ["c0"]}},
        },
        "global": {
            "reward_fn.get_rewards.state": {
                "original": {"x": {a: 3.0, b: 3.0}},
                "final": {"x": {a: 50.0, b: 60.0}},
                "by": ["c0"],
            }
        },
    }


def test_render_is_not_recorded() -> None:
    class Ghost(Controller):
        def before(self, ctx: HookContext, args: dict[str, Any]) -> Any:
            return {"state": State({a: 9.0})} if ctx.method == "render" else None

    lab = Lab(Ghost())
    lab.env.reset()
    lab.env.render()
    assert lab.parts.received["rendered"].x == {a: 9.0}
    lab.step()
    assert lab.last.control is None


def test_values_changed_in_place() -> None:
    class Careless(Controller):
        def on_obs(self, ctx: HookContext, obs: dict[str, Any]) -> Any:
            obs[a][0] = 99.0
            del obs[b]  # its own copy of the dict
            return {a: obs[a]}

    lab = Lab(Careless())
    assert same(lab.env.reset()) == {A: [99.0], B: [1.0]}
    assert lab.last.control is not None
    assert same(lab.last.control["agents"][a]["obs"]) == {"original": [1.0], "final": [99.0], "by": ["c0"]}


def test_values_that_can_not_be_stored() -> None:
    class Strange(Controller):
        def on_rewards(self, ctx: HookContext, rewards: dict[str, Any]) -> Any:
            return {a: object(), b: {"parts": [1.0, object()]}}

        def on_reset_state(self, ctx: HookContext, state: State) -> Any:
            return state

    lab = Lab(Strange(), codec=None)
    lab.env.reset()
    assert lab.last.control is not None and lab.last.control["global"] == {"reset_state": {"by": ["c0"]}}
    lab.step()
    assert lab.last.control["agents"] == {
        a: {"reward": {"original": 3.0, "by": ["c0"]}},
        b: {"reward": {"original": 3.0, "final": {"parts": [1.0, None]}, "by": ["c0"]}},
    }


@pytest.mark.parametrize(
    ("returned", "expected"),
    [
        ({b: 9.0}, f"ValueError: it changed the agent {b}, which it wasn't given"),
        ({"nobody": 9.0}, "ValueError: there is no agent nobody"),
        ([9.0], "TypeError: a hook returns a dict with the agents to change, not list"),
        (RuntimeError("oops"), "RuntimeError: oops"),
    ],
)
def test_a_controller_that_fails_is_turned_off(returned: Any, expected: str) -> None:
    class Bad(Controller):
        closed = False

        def on_rewards(self, ctx: HookContext, rewards: dict[str, Any]) -> Any:
            if isinstance(returned, Exception):
                raise returned
            return returned

        def close(self) -> None:
            self.closed = True

    class Good(Controller):
        def on_rewards(self, ctx: HookContext, rewards: dict[str, Any]) -> Any:
            return {a: rewards[a] + 1}

    bad = Bad()
    lab = Lab(LoadedController(bad, [a]), Good())
    lab.env.reset()
    for reward in (4.0, 6.0):  # the same step goes on with the others
        assert lab.step()[1] == {A: reward, B: reward - 1}
    assert lab.turned_off == [{"probe": "c0", "error": expected}]
    assert bad.closed
    assert lab.last.control is not None and lab.last.control["agents"][a]["reward"]["by"] == ["c1"]


def test_a_controller_that_fails_after_a_change() -> None:
    class Half(Controller):
        def after(self, ctx: HookContext, args: dict[str, Any], result: Any) -> Any:
            return {a: 1000.0} if ctx.method == "get_rewards" else None

        def on_rewards(self, ctx: HookContext, rewards: dict[str, Any]) -> Any:
            raise RuntimeError("oops")

    lab = Lab(Half())
    lab.env.reset()
    assert lab.step()[1] == {A: 3.0, B: 3.0}  # nothing of it is kept
    assert lab.last.control is None


def test_wrong_hooks() -> None:
    class NoArgument(Controller):
        def before(self, ctx: HookContext, args: dict[str, Any]) -> Any:
            return {"action": 1} if ctx.method == "parse_actions" else None

    class Nothing(Controller):
        def after(self, ctx: HookContext, args: dict[str, Any], result: Any) -> Any:
            return 1 if ctx.method == "reset" else None

    lab = Lab(NoArgument(), Nothing())
    lab.env.reset()
    lab.step()
    assert [event["error"] for event in lab.turned_off] == [
        "ValueError: obs_builder.reset returns nothing, so there is nothing to change",
        "ValueError: action_parser.parse_actions has no argument action",
    ]


def test_lifecycle_and_position() -> None:
    log: list[Any] = []

    class Life(Controller):
        def reset(self) -> None:
            log.append("reset")

        def close(self) -> None:
            log.append("close")

        def on_obs(self, ctx: HookContext, obs: dict[str, Any]) -> Any:
            log.append((ctx.episode, ctx.t, ctx.state.x[a], ctx.shared_info["made"]))

    lab = Lab(Life())
    lab.env.reset()
    lab.step()
    lab.env.set_state(State({a: 4.0, b: 4.0}))
    lab.env.close()
    assert log == ["reset", (0, 0, 1.0, "create"), (0, 1, 3.0, "step"), "reset", (1, 0, 4.0, "create"), "close"]


def test_alter_state_is_recorded_at_the_next_step() -> None:
    lab = Lab()
    lab.env.reset()
    lab.env.alter_state(State({a: 10.0, b: 1.0}))
    lab.env.alter_state(State({a: 20.0, b: 1.0}), by="other")
    lab.step()
    assert lab.last.control == {
        "agents": {},
        "global": {
            "alter_state": {
                "original": {"x": {a: 1.0, b: 1.0}},
                "final": {"x": {a: 20.0, b: 1.0}},
                "by": ["user", "other"],
            }
        },
    }
    lab.step()
    assert lab.last.control is None
    lab.env.alter_state(State({a: 10.0, b: 1.0}))
    lab.env.reset()  # the episode it changed has no other step
    assert lab.last.control is None


def test_refused_alter_state_is_not_recorded() -> None:
    lab = Lab()
    lab.env.reset()
    with pytest.raises(InvalidStateError, match="can't add or remove agents"):
        lab.env.alter_state(State({a: 5.0}))
    assert lab.env.state.x == {a: 1.0, b: 1.0} and lab.env.agents == [A, B]
    lab.step()
    assert lab.last.control is None


def test_changes_of_a_failed_step_are_forgotten() -> None:
    class Once(Controller):
        def on_actions(self, ctx: HookContext, actions: dict[str, Any]) -> Any:
            return {a: "wrong"} if actions[a] == 0 else None

    lab = Lab(Once())
    lab.env.reset()
    lab.env.alter_state(State({a: 5.0, b: 5.0}))
    with pytest.raises(TypeError):
        lab.step(0)
    lab.step()
    assert lab.last.control is not None
    assert lab.last.control["agents"] == {} and set(lab.last.control["global"]) == {"alter_state"}
