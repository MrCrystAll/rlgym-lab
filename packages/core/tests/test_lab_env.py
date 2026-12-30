import copy
from collections.abc import Callable
from typing import Any, TypedDict, cast

import pytest
from rlgym.api import (
    ActionParser,
    DoneCondition,
    ObsBuilder,
    Renderer,
    RewardFunction,
    RLGym,
    SharedInfoProvider,
    StateMutator,
    TransitionEngine,
)
from rlgym_lab.core.lab_env import LabEnv
from rlgym_lab.core.observer import Collected, EpisodeEnd, EpisodeStart, Observer, StepContext
from typing_extensions import assert_type

# A small env where each agent has a position and moves by twice its action. Like many real engines,
# it changes the same state object at every step.
State = dict[Any, float]


class Engine(TransitionEngine[Any, State, float]):
    def __init__(self, agents: list[Any]) -> None:
        self.names = agents
        self.settings = {"gain": 1.0}
        self.closed = False
        self.positions: State = {}

    @property
    def agents(self) -> list[Any]:
        return list(self.positions)

    @property
    def max_num_agents(self) -> int:
        return len(self.names)

    @property
    def state(self) -> State:
        return self.positions

    @property
    def config(self) -> dict[str, Any]:
        return self.settings

    @config.setter
    def config(self, value: dict[str, Any]) -> None:
        self.settings = value

    def step(self, actions: dict[Any, float], shared_info: dict[str, Any]) -> State:
        for agent, action in actions.items():
            self.positions[agent] += action * self.settings["gain"]
        return self.positions

    def create_base_state(self) -> State:
        self.positions = dict.fromkeys(self.names, 0.0)
        return self.positions

    def set_state(self, desired_state: State, shared_info: dict[str, Any]) -> State:
        self.positions = {agent: min(x, 100.0) for agent, x in desired_state.items()}
        return self.positions

    def close(self) -> None:
        self.closed = True


class Mutator(StateMutator[State]):
    def apply(self, state: State, shared_info: dict[str, Any]) -> None:
        for agent in state:
            state[agent] = 1.0


class Obs(ObsBuilder[Any, list[float], State, int]):
    """Counts its calls, like an obs builder that stacks frames."""

    def __init__(self) -> None:
        self.calls = 0

    def get_obs_space(self, agent: Any) -> int:
        return 2

    def reset(self, agents: list[Any], initial_state: State, shared_info: dict[str, Any]) -> None:
        self.calls = 0

    def build_obs(self, agents: list[Any], state: State, shared_info: dict[str, Any]) -> dict[Any, list[float]]:
        self.calls += 1
        return {agent: [state[agent], self.calls] for agent in agents}


class Parser(ActionParser[Any, int, float, State, int]):
    def get_action_space(self, agent: Any) -> int:
        return 3

    def reset(self, agents: list[Any], initial_state: State, shared_info: dict[str, Any]) -> None:
        pass

    def parse_actions(self, actions: dict[Any, int], state: State, shared_info: dict[str, Any]) -> dict[Any, float]:
        return {agent: action * 2.0 for agent, action in actions.items()}


class Reward(RewardFunction[Any, State, float]):
    def reset(self, agents: list[Any], initial_state: State, shared_info: dict[str, Any]) -> None:
        pass

    def get_rewards(
        self,
        agents: list[Any],
        state: State,
        is_terminated: dict[Any, bool],
        is_truncated: dict[Any, bool],
        shared_info: dict[str, Any],
    ) -> dict[Any, float]:
        return dict(state)


class PastTen(DoneCondition[Any, State]):
    def reset(self, agents: list[Any], initial_state: State, shared_info: dict[str, Any]) -> None:
        pass

    def is_done(self, agents: list[Any], state: State, shared_info: dict[str, Any]) -> dict[Any, bool]:
        return {agent: state[agent] > 10 for agent in agents}


class AfterSteps(DoneCondition[Any, State]):
    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.steps = 0

    def reset(self, agents: list[Any], initial_state: State, shared_info: dict[str, Any]) -> None:
        self.steps = 0

    def is_done(self, agents: list[Any], state: State, shared_info: dict[str, Any]) -> dict[Any, bool]:
        self.steps += 1
        return dict.fromkeys(agents, self.steps >= self.limit)


class Info(SharedInfoProvider[Any, State]):
    def create(self, shared_info: dict[str, Any]) -> dict[str, Any]:
        return {"steps": 0}

    def set_state(self, agents: list[Any], initial_state: State, shared_info: dict[str, Any]) -> dict[str, Any]:
        return shared_info

    def step(self, agents: list[Any], state: State, shared_info: dict[str, Any]) -> dict[str, Any]:
        return {"steps": shared_info["steps"] + 1}


class Screen(Renderer[State]):
    def __init__(self) -> None:
        self.shown: list[State] = []

    def render(self, state: State, shared_info: dict[str, Any]) -> None:
        self.shown.append(dict(state))

    def close(self) -> None:
        pass


Env = RLGym[Any, Any, Any, Any, Any, Any, Any, Any]


def make_env(agents: list[Any] | None = None, limit: int = 5, cls: type[Env] = RLGym) -> Env:
    return cls(
        Mutator(),
        Obs(),
        Parser(),
        Reward(),
        Engine(agents or ["a", "b"]),
        PastTen(),
        AfterSteps(limit),
        Info(),
        Screen(),
    )


class Everything(Observer):
    """Records all it is given."""

    def __init__(self) -> None:
        self.calls: list[Any] = []

    def on_run_start(self, run: str) -> None:
        self.calls.append(("run", run))

    def on_episode_start(self, episode: EpisodeStart) -> None:
        self.calls.append(("start", episode.episode))

    def collect(self, step: StepContext) -> Collected[Any, Any]:
        self.calls.append(("collect", step.t))
        fields = ("obs", "actions", "engine_actions", "rewards", "terminated", "truncated")
        values: dict[str, dict[str, Any] | None] = {name: getattr(step, name) for name in fields}
        return Collected(
            agents={
                agent: {name: None if value is None else value.get(agent) for name, value in values.items()}
                for agent in step.agents
            },
            shared={"state": dict(step.state), "shared_info": step.shared_info},
        )

    def on_episode_end(self, episode: EpisodeEnd) -> None:
        self.calls.append(("end", episode.reason))

    def close(self) -> None:
        self.calls.append("close")


class Lab:
    """A LabEnv and the events it sent."""

    def __init__(self, env: Env, **observers: Observer) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.formats: list[dict[str, Any]] = []  # the "channels" events, apart from the others
        self.env = LabEnv(env, self.receive, observers)

    def receive(self, kind: str, payload: dict[str, Any]) -> None:
        if kind == "channels":
            self.formats.append(copy.deepcopy(payload))
        else:
            self.events.append((kind, copy.deepcopy(payload)))

    def of_kind(self, kind: str) -> list[dict[str, Any]]:
        return [payload for name, payload in self.events if name == kind]

    @property
    def kinds(self) -> list[str]:
        return [kind for kind, _ in self.events]


def test_step_zero_has_a_state_and_nothing_done_yet() -> None:
    lab = Lab(make_env(["a"]), all=Everything())
    lab.env.reset()
    assert lab.events == [
        (
            "episode_start",
            {"run": "run", "episode": 0, "started_by": "reset", "continues_from": None, "agents": ["a"]},
        ),
        (
            "step",
            {
                "run": "run",
                "episode": 0,
                "t": 0,
                "channels": {
                    "all": {
                        "agents": {
                            "a": {
                                "obs": [1.0, 1],
                                "actions": None,
                                "engine_actions": None,
                                "rewards": None,
                                "terminated": None,
                                "truncated": None,
                            }
                        },
                        "global": {"state": {"a": 1.0}, "shared_info": {"steps": 0}},
                    }
                },
            },
        ),
    ]


def test_step_has_what_happened_and_the_state_after_it() -> None:
    lab = Lab(make_env(["a"]), all=Everything())
    lab.env.reset()
    result = lab.env.step({"a": 2})
    assert result == ({"a": [5.0, 2]}, {"a": 5.0}, {"a": False}, {"a": False})
    first, second = lab.of_kind("step")
    assert second["t"] == 1
    assert second["channels"]["all"] == {
        "agents": {
            "a": {
                "obs": [5.0, 2],
                "actions": 2,
                "engine_actions": 4.0,
                "rewards": 5.0,
                "terminated": False,
                "truncated": False,
            }
        },
        "global": {"state": {"a": 5.0}, "shared_info": {"steps": 1}},
    }
    # The engine changed the same object, but what was recorded before didn't move.
    assert first["channels"]["all"]["global"]["state"] == {"a": 1.0}


def test_wrapped_env_gives_the_same_results() -> None:
    env, lab = make_env(), Lab(make_env(), all=Everything())
    for _ in range(3):
        assert lab.env.reset() == env.reset()
        for step in range(5):
            assert lab.env.step({"a": step % 2, "b": 0}) == env.step({"a": step % 2, "b": 0})


def test_episode_ends_when_every_agent_is_done() -> None:
    lab = Lab(make_env())
    lab.env.reset()
    lab.env.step({"a": 9, "b": 0})
    assert "episode_end" not in lab.kinds  # b is still playing
    lab.env.step({"a": 0, "b": 9})
    assert lab.events[-1] == ("episode_end", {"run": "run", "episode": 0, "reason": "terminated", "length": 2})
    lab.env.reset()
    assert lab.kinds.count("episode_end") == 1
    assert lab.of_kind("episode_start")[-1]["episode"] == 1


def test_reason_of_the_end() -> None:
    lab = Lab(make_env(limit=2))
    lab.env.reset()
    lab.env.step({"a": 0, "b": 0})
    lab.env.step({"a": 0, "b": 0})  # time limit
    lab.env.reset()
    lab.env.step({"a": 0, "b": 0})
    lab.env.reset()  # cut short
    lab.env.close()
    assert [(end["reason"], end["length"]) for end in lab.of_kind("episode_end")] == [
        ("truncated", 2),
        ("stopped", 1),
        ("stopped", 0),
    ]


def test_set_state_starts_a_linked_episode() -> None:
    lab = Lab(make_env(), all=Everything())
    lab.env.reset()
    lab.env.step({"a": 1, "b": 1})
    obs = lab.env.set_state({"a": 500.0, "b": 2.0})
    # The engine limited a to 100: the real state is recorded, not the requested one.
    assert obs == {"a": [100.0, 1], "b": [2.0, 1]}
    assert lab.kinds[-3:] == ["episode_end", "episode_start", "step"]
    end, start, step = (payload for _, payload in lab.events[-3:])
    assert end["reason"] == "set_state"
    assert (start["started_by"], start["continues_from"]) == ("set_state", {"episode": 0, "t": 1})
    assert (step["t"], step["channels"]["all"]["global"]["state"]) == (0, {"a": 100.0, "b": 2.0})
    assert step["channels"]["all"]["agents"]["a"]["actions"] is None


def test_set_state_restarts_the_time_limit() -> None:
    # RLGym.set_state alone would let the limit reach 5 after one more step.
    lab = Lab(make_env(limit=5))
    lab.env.reset()
    for _ in range(4):
        lab.env.step({"a": 0, "b": 0})
    lab.env.set_state({"a": 0.0, "b": 0.0})
    for _ in range(4):
        assert lab.env.step({"a": 0, "b": 0})[3] == {"a": False, "b": False}
    assert lab.env.step({"a": 0, "b": 0})[3] == {"a": True, "b": True}


def test_set_state_after_the_end_of_an_episode() -> None:
    lab = Lab(make_env(limit=1))
    lab.env.reset()
    lab.env.step({"a": 0, "b": 0})
    lab.env.set_state({"a": 0.0, "b": 0.0})
    assert [end["reason"] for end in lab.of_kind("episode_end")] == ["truncated"]
    assert lab.of_kind("episode_start")[-1]["continues_from"] == {"episode": 0, "t": 1}


def test_set_state_before_any_reset() -> None:
    lab = Lab(make_env())
    assert lab.env.set_state({"a": 3.0}) == {"a": [3.0, 1]}
    assert lab.kinds == ["episode_start", "step"]
    (start,) = lab.of_kind("episode_start")
    assert (start["episode"], start["started_by"], start["continues_from"]) == (0, "set_state", None)


def test_steps_after_the_end_work_but_are_not_recorded(caplog: pytest.LogCaptureFixture) -> None:
    lab, env = Lab(make_env(limit=1)), make_env(limit=1)
    for each in (lab.env, env):
        each.reset()
        each.step({"a": 0, "b": 0})
    recorded = len(lab.events)
    for _ in range(3):
        assert lab.env.step({"a": 1, "b": 0}) == env.step({"a": 1, "b": 0})
    assert len(lab.events) == recorded
    assert [record.message for record in caplog.records] == [
        "the env is stepped outside an episode: this is not recorded until it is reset"
    ]
    lab.env.reset()
    assert lab.kinds[-2:] == ["episode_start", "step"]


def test_it_is_an_rlgym() -> None:
    class Custom(RLGym[Any, Any, Any, Any, Any, Any, Any, Any]):
        level = 1

        def action_space(self, agent: Any) -> Any:
            return "custom"

    env = make_env(cls=Custom)
    lab = Lab(env).env
    lab.reset()
    assert isinstance(lab, RLGym)
    assert (lab.agents, lab.state) == (["a", "b"], {"a": 1.0, "b": 1.0})
    # What the user changed in their own class is kept.
    assert lab.action_space("a") == "custom" and lab.action_spaces == {"a": "custom", "b": "custom"}
    assert lab.observation_space("a") == 2 and lab.observation_spaces == {"a": 2, "b": 2}
    assert lab.level == 1
    lab.level = 2
    lab.shared_info = {"steps": 7}
    assert (cast(Any, env).level, env.shared_info) == (2, {"steps": 7})
    lab.step({"a": 0, "b": 0})
    assert lab.shared_info == {"steps": 8}
    assert lab.transition_engine is env.transition_engine
    with pytest.raises(AttributeError, match="nothing"):
        _ = lab.nothing


def ignore(kind: str, payload: dict[str, Any]) -> None:
    pass


def test_types_come_from_the_user_env() -> None:
    # The type checker does the real check here.
    lab = LabEnv(RLGym(Mutator(), Obs(), Parser(), Reward(), Engine(["a"]), PastTen(), AfterSteps(5), Info()), ignore)
    obs = lab.reset()
    assert_type(obs, dict[Any, list[float]])
    assert_type(lab.state, State)
    assert_type(lab.action_space("a"), int)
    with pytest.raises(TypeError):
        lab.step({"a": "left"})  # pyright: ignore[reportArgumentType]


def test_every_part_of_rlgym_goes_to_the_user_env() -> None:
    # A method RLGym adds later would otherwise run on LabEnv, and miss what the user changed.
    public = {name for name in vars(RLGym) if not name.startswith("_")}
    assert public <= vars(LabEnv).keys()


def test_env_that_steps_inside_reset() -> None:
    class Impatient(RLGym[Any, Any, Any, Any, Any, Any, Any, Any]):
        def reset(self) -> dict[Any, Any]:
            super().reset()
            return self.step(dict.fromkeys(self.agents, 1))[0]

    lab = Lab(make_env(["a"], cls=Impatient), all=Everything())
    assert lab.env.reset() == {"a": [3.0, 2]}
    (step,) = lab.of_kind("step")
    assert step["t"] == 0
    assert step["channels"]["all"]["agents"]["a"]["engine_actions"] is None


def test_agents_that_come_and_go() -> None:
    env = make_env()
    engine: Any = env.transition_engine
    lab = Lab(env, all=Everything())
    lab.env.reset()
    engine.positions["c"] = engine.positions.pop("b")
    lab.env.step({"a": 0})
    assert lab.kinds[-3:] == ["agent_joined", "agent_left", "step"]
    assert lab.of_kind("agent_joined") == [{"run": "run", "episode": 0, "t": 1, "agent": "c"}]
    assert list(lab.of_kind("step")[-1]["channels"]["all"]["agents"]) == ["a", "c"]


def test_agent_ids_that_are_not_text() -> None:
    lab = Lab(make_env([1, "1", ("blue", 0)]), all=Everything())
    assert list(lab.env.reset()) == [1, "1", ("blue", 0)]
    lab.env.step({1: 1, "1": 0, ("blue", 0): 0})
    assert lab.of_kind("episode_start")[0]["agents"] == ["1", "1-2", "('blue', 0)"]
    agents = lab.of_kind("step")[-1]["channels"]["all"]["agents"]
    assert [agent["actions"] for agent in agents.values()] == [1, 0, 0]


def test_order_of_the_observer_calls() -> None:
    observer = Everything()
    lab = Lab(make_env(limit=1), all=observer)
    lab.env.reset()
    lab.env.step({"a": 0, "b": 0})
    lab.env.close()
    assert observer.calls == [
        ("run", "run"),
        ("start", 0),
        ("collect", 0),
        ("collect", 1),
        ("end", "truncated"),
        "close",
    ]


def fail(*_: Any) -> Any:
    raise ValueError("oops")


def returns(value: Any) -> Callable[..., Any]:
    return lambda *_: value


@pytest.mark.parametrize(
    ("method", "replacement", "expected"),
    [
        ("on_run_start", fail, "ValueError: oops"),
        ("on_episode_start", fail, "ValueError: oops"),
        ("collect", fail, "ValueError: oops"),
        ("on_episode_end", fail, "ValueError: oops"),
        ("collect", returns({"agents": {}}), "TypeError: collect must return a Collected or None, not dict"),
        ("collect", returns(Collected(agents=[1])), 'TypeError: the "agents" of a Collected must be a dict'),  # pyright: ignore
        ("collect", returns(Collected(shared=1)), 'TypeError: the "shared" of a Collected must be a dict'),
        (
            "collect",
            returns(Collected(agents={"z": 1})),
            "ValueError: collect returned agents that aren't in the env: z",
        ),
    ],
)
def test_broken_observer_is_turned_off_and_the_env_goes_on(method: str, replacement: Any, expected: str) -> None:
    broken = type("Broken", (Everything,), {method: replacement})()
    lab = Lab(make_env(limit=2), broken=broken, fine=Everything())
    for _ in range(2):
        lab.env.reset()
        lab.env.step({"a": 0, "b": 0})
        lab.env.step({"a": 0, "b": 0})
    assert lab.of_kind("probe_disabled") == [{"probe": "broken", "error": expected}]
    assert broken.calls[-1] == "close"
    steps = lab.of_kind("step")
    assert len(steps) == 6 and all("fine" in step["channels"] for step in steps)
    assert "broken" not in steps[-1]["channels"]


class Script(Observer):
    """Collects the given global values, one per step."""

    def __init__(self, *values: Any) -> None:
        self.values = list(values)

    def collect(self, step: StepContext) -> Collected[Any, Any] | None:
        value = self.values.pop(0)
        return None if value is None else Collected(shared=value)


def play(lab: Lab, steps: int) -> list[Any]:
    lab.env.reset()
    for _ in range(steps):
        lab.env.step({"a": 0, "b": 0})
    return [step["channels"] for step in lab.of_kind("step")]


def test_formats_are_announced_once_known() -> None:
    lab = Lab(make_env(), all=Everything(), late=Script(None, None, {"x": 1}, {"x": 2}))
    play(lab, 3)
    before, after, late = lab.formats
    assert before["all"]["agents"] == {
        "obs": "list<float64>",
        "actions": "null",
        "engine_actions": "null",
        "rewards": "null",
        "terminated": "null",
        "truncated": "null",
    }
    assert before["all"]["global"] == {"state": {"a": "float64", "b": "float64"}, "shared_info": {"steps": "int64"}}
    assert after["all"]["agents"] == {
        "obs": "list<float64>",
        "actions": "int64",
        "engine_actions": "float64",
        "rewards": "float64",
        "terminated": "bool",
        "truncated": "bool",
    }
    assert "late" not in after
    assert late == {**after, "late": {"global": {"x": "int64"}}}


def test_change_of_type_is_warned_about_once(caplog: pytest.LogCaptureFixture) -> None:
    lab = Lab(make_env(), odd=Script({"x": 1}, {"x": 0.5}, {"x": "text"}, {"x": "text"}))
    assert [channels["odd"]["global"]["x"] for channels in play(lab, 3)] == [1, 0.5, "text", "text"]
    # From integers to floats is fine, and announced.
    assert [formats["odd"]["global"]["x"] for formats in lab.formats] == ["int64", "float64"]
    (record,) = caplog.records
    assert "odd changed type" in record.message


class Values(TypedDict):
    seen: Any
    hits: dict[str, int]


def test_format_comes_from_the_return_type(caplog: pytest.LogCaptureFixture) -> None:
    class Typed(Script):
        def collect(self, step: StepContext) -> Collected[None, Values] | None:
            return super().collect(step)

    lab = Lab(make_env(), typed=Typed({"seen": None, "hits": {"a": 1}}, {"seen": 1, "hits": {"b": 1}}))
    play(lab, 1)
    # The keys of a declared dict may change, and Any is found from the values.
    assert lab.formats == [
        {"typed": {"global": {"seen": "null", "hits": "map<str,int64>"}}},
        {"typed": {"global": {"seen": "int64", "hits": "map<str,int64>"}}},
    ]
    assert caplog.records == []


def test_declared_values_are_announced_before_they_are_seen() -> None:
    class Late(Observer):
        def collect(self, step: StepContext) -> Collected[bool, dict[str, float]]:
            return Collected(shared={"x": 0.5}) if step.t == 0 else Collected(agents={"a": True})

    lab = Lab(make_env(), late=Late())
    play(lab, 1)
    assert lab.formats == [{"late": {"agents": "bool", "global": "map<str,float64>"}}]


def test_types_that_can_not_be_read(caplog: pytest.LogCaptureFixture) -> None:
    class Hidden(Script):
        def collect(self, step: StepContext) -> Any:
            return super().collect(step)

    Hidden.collect.__annotations__["return"] = "Collected[None, OnlyForTypeCheckers]"
    lab = Lab(make_env(), hidden=Hidden({"x": 1}, {"x": 2}))
    play(lab, 1)
    assert lab.formats == [{"hidden": {"global": {"x": "int64"}}}]
    (record,) = caplog.records
    assert "hidden: the types of collect can't be read" in record.message
    assert "OnlyForTypeCheckers" in record.message


def test_values_that_are_not_plain_become_null(caplog: pytest.LogCaptureFixture) -> None:
    lab = Lab(make_env(), odd=Script({"x": [1, object()]}, {"x": [1, {2, 3}]}), fine=Script({"x": (1, 2)}, {"x": (3,)}))
    channels = play(lab, 1)
    assert [each["odd"] for each in channels] == [{"global": {"x": [1, None]}}] * 2
    assert [each["fine"] for each in channels] == [{"global": {"x": [1, 2]}}, {"global": {"x": [3]}}]
    assert [record.message for record in caplog.records] == [
        "odd: object can't be recorded without a converter, null is stored"
    ]


def test_observer_that_records_nothing() -> None:
    lab = Lab(make_env(), quiet=Observer())
    lab.env.reset()
    assert lab.of_kind("step")[0]["channels"] == {}


def test_components_still_look_like_themselves() -> None:
    env = make_env()
    engine: Any = env.transition_engine
    lab = Lab(env)
    wrapped: Any = env.transition_engine
    assert isinstance(wrapped, Engine) and wrapped.names is engine.names
    wrapped.config = {"gain": 10.0}
    assert engine.settings == {"gain": 10.0}
    lab.env.reset()
    lab.env.render()
    screen: Any = env.renderer
    assert screen.shown == [{"a": 1.0, "b": 1.0}]
    lab.env.close()
    assert engine.closed
