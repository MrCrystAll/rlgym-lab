"""Runs a user's ``RLGym``, tracks its episodes and lets observers see every step (ADR 008)."""

import logging
from collections.abc import Callable, Mapping
from dataclasses import asdict
from functools import partial
from typing import Any, cast

from rlgym.api import RLGym
from rlgym.api.typing import (
    ActionSpaceType,
    ActionType,
    AgentID,
    EngineActionType,
    ObsSpaceType,
    ObsType,
    RewardType,
    StateType,
)
from rlgym_lab.core.agent_names import AgentNames
from rlgym_lab.core.channel_formats import ChannelFormats
from rlgym_lab.core.codec import InvalidStateError, StateCodec
from rlgym_lab.core.components import wrap_components
from rlgym_lab.core.control import ALTER_STATE, ControllerChain, snapshot_state
from rlgym_lab.core.controller import LoadedController
from rlgym_lab.core.env_types import read_env_types
from rlgym_lab.core.observer import Collected, EndReason, EpisodeEnd, EpisodeStart, Observer, StartedBy, StepContext
from rlgym_lab.core.plain import describe_type, to_plain

_log = logging.getLogger(__name__)

Emit = Callable[[str, dict[str, Any]], None]
"""Receives each event's kind and payload, described in ``docs/specs/protocol.md``.

It must encode or copy the payload before it returns: the env may reuse the same objects at the next step.
"""


class LabEnv(
    RLGym[AgentID, ObsType, ActionType, EngineActionType, RewardType, StateType, ObsSpaceType, ActionSpaceType]
):
    """A user's env, seen by the lab. The user changes nothing in how they build it.

    It can be used wherever an ``RLGym`` is expected. Everything goes on to the user's env, so what
    they changed in a class of their own still works.

    :param env: the env. Its components are replaced by stand-ins that behave the same.
    :type env: RLGym
    :param emit: receives the events.
    :type emit: Emit
    :param observers: the observers, by the name of their channel.
    :type observers: Mapping[str, Observer] | None
    :param codec: the codec of the env's state, if there is one.
    :type codec: StateCodec | None
    :param run: the run's id.
    :type run: str
    :param controllers: the controllers, by id, in the order they act.
    :type controllers: Mapping[str, LoadedController] | None
    """

    def __init__(
        self,
        env: RLGym[
            AgentID, ObsType, ActionType, EngineActionType, RewardType, StateType, ObsSpaceType, ActionSpaceType
        ],
        emit: Emit,
        observers: Mapping[str, Observer] | None = None,
        codec: StateCodec[StateType, Any] | None = None,
        run: str = "run",
        controllers: Mapping[str, LoadedController] | None = None,
    ) -> None:
        # RLGym.__init__ is not called: it would build a second env out of the same components.
        self.env = env
        self.run = run
        self._emit = emit
        self._observers = dict(observers or {})
        self._codec = codec
        self._names = AgentNames()
        self._control = ControllerChain(controllers or {}, env, self._names, codec, self._controller_failed)
        self._agents: list[str] = []
        self._episode = -1
        self._t = 0
        self._running = False
        self._last_reason: EndReason = "stopped"
        self._engine_actions: dict[AgentID, EngineActionType] | None = None
        self._jumping = False
        self._warned = False
        self._formats = ChannelFormats(codec, read_env_types(env))
        self._not_plain: set[str] = set()  # channels already warned about
        wrap_components(env, self._intercept)
        for channel in list(self._observers):
            self._call(channel, lambda observer: observer.on_run_start(run))

    def __getattr__(self, name: str) -> Any:
        """Read what isn't defined here from the user's env: components, shared info, their own attributes."""
        if name == "env":  # not set yet, such as in a copy being made
            raise AttributeError(name)
        return getattr(self.env, name)

    def __setattr__(self, name: str, value: Any) -> None:
        if name in ("env", "run") or name.startswith("_"):
            super().__setattr__(name, value)
        else:
            setattr(self.env, name, value)

    @property
    def agents(self) -> list[AgentID]:
        """The agents of the env."""
        return self.env.agents

    @property
    def agent_keys(self) -> dict[AgentID, str]:
        """The name of each agent in messages, by its id in the env."""
        return {agent: self._names.key(agent) for agent in self.env.agents}

    @property
    def lab_position(self) -> dict[str, Any]:
        """Where the env is: ``episode``, ``t``, and ``running``, which is False once the episode is over."""
        return {"episode": self._episode, "t": self._t, "running": self._running}

    @property
    def state(self) -> StateType:
        """The state of the env."""
        return self.env.state

    @property
    def action_spaces(self) -> dict[AgentID, ActionSpaceType]:
        """The action space of each agent."""
        return self.env.action_spaces

    @property
    def observation_spaces(self) -> dict[AgentID, ObsSpaceType]:
        """The observation space of each agent."""
        return self.env.observation_spaces

    def action_space(self, agent: AgentID) -> ActionSpaceType:
        """The action space of an agent.

        :param agent: the agent.
        :type agent: AgentID
        :return: its space, in the format of the env.
        :rtype: ActionSpaceType
        """
        return self.env.action_space(agent)

    def observation_space(self, agent: AgentID) -> ObsSpaceType:
        """The observation space of an agent.

        :param agent: the agent.
        :type agent: AgentID
        :return: its space, in the format of the env.
        :rtype: ObsSpaceType
        """
        return self.env.observation_space(agent)

    def reset(self) -> dict[AgentID, ObsType]:
        """Start a new episode.

        :return: the obs of each agent.
        :rtype: dict[AgentID, ObsType]
        """
        self._control.begin(self._episode + 1, 0)
        obs = self.env.reset()
        self._end_episode(self._last_reason)
        self._start_episode("reset", None, obs)
        return obs

    def set_state(self, desired_state: StateType) -> dict[AgentID, ObsType]:
        """Jump to a state. It ends the episode and starts a new one, linked to it.

        The engine may not apply everything that was asked: ``env.state`` has the actual state.

        :param desired_state: the state to jump to.
        :type desired_state: StateType
        :return: the obs of each agent.
        :rtype: dict[AgentID, ObsType]
        """
        self._control.begin(self._episode + 1, 0)
        self._jumping = True
        try:
            obs = self.env.set_state(desired_state)
        finally:
            self._jumping = False
        origin = {"episode": self._episode, "t": self._t} if self._episode >= 0 else None
        self._end_episode("set_state")
        self._start_episode("set_state", origin, obs)
        return obs

    def alter_state(self, desired_state: StateType, by: str = "user") -> StateType:
        """Change the world between two steps. The episode continues, and the next step records the change.

        Only the engine is told: the obs builder isn't called again, since it may remember its
        calls. So the agents act once more on the obs they already have, which is also the one
        that was recorded, and see the change after the next step.

        :param desired_state: the state to put the engine in.
        :type desired_state: StateType
        :param by: who asked for it, for ``core.control``.
        :type by: str
        :return: the state the engine actually applied.
        :rtype: StateType
        :raises RuntimeError: if no episode is running.
        :raises InvalidStateError: if it would add or remove agents. With a codec, the state from
            before is put back.
        """
        if not self._running:
            raise RuntimeError("no episode is running, so there is nothing to alter")
        engine, agents = self.env.transition_engine, set(self.env.agents)
        before = snapshot_state(self.env.state, self._codec)
        engine.set_state(desired_state, self.env.shared_info)
        if set(self.env.agents) != agents:
            # Only the engine knows which agents a state has, so this can't be checked first.
            if self._codec is not None:
                engine.set_state(self._codec.load(before), self.env.shared_info)
            raise InvalidStateError(["alter_state can't add or remove agents, only set_state can"])
        after = snapshot_state(self.env.state, self._codec)
        self._control.changes.add(ALTER_STATE, None, before, after, [by])
        return self.env.state

    def step(
        self, actions: dict[AgentID, ActionType]
    ) -> tuple[dict[AgentID, ObsType], dict[AgentID, RewardType], dict[AgentID, bool], dict[AgentID, bool]]:
        """Advance the env by one step. The episode ends when every agent is terminated or truncated.

        As with any RLGym, the env can go on after that, but nothing is recorded until the next
        reset or jump.

        :param actions: the action of each agent.
        :type actions: dict[AgentID, ActionType]
        :return: the obs, reward, terminated and truncated of each agent, as ``RLGym.step`` does.
        :rtype: tuple[dict[AgentID, ObsType], dict[AgentID, RewardType], dict[AgentID, bool], dict[AgentID, bool]]
        """
        if not self._running:
            if not self._warned:
                self._warned = True
                _log.warning("the env is stepped outside an episode: this is not recorded until it is reset")
            return self.env.step(actions)
        self._engine_actions = None
        self._control.begin(self._episode, self._t + 1)
        obs, rewards, terminated, truncated = self.env.step(actions)
        self._t += 1
        done: EndReason = "truncated" if any(truncated.values()) else "stopped"
        self._last_reason = "terminated" if any(terminated.values()) else done
        self._update_agents()
        self._observe(obs, actions, rewards, terminated, truncated)
        if all(terminated.get(agent) or truncated.get(agent) for agent in {*terminated, *truncated}):
            self._end_episode(self._last_reason)
        return obs, rewards, terminated, truncated

    def render(self) -> Any:
        """Show the current state with the env's renderer."""
        return self.env.render()

    def close(self) -> None:
        """End the episode, then close the observers and the env."""
        self._end_episode(self._last_reason)
        for channel in list(self._observers):
            self._call(channel, lambda observer: observer.close())
        self._observers.clear()
        self._control.close()
        self.env.close()

    def _intercept(
        self, component: str, method: str, function: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any]
    ) -> Any:
        if self._jumping and (component, method) == ("obs_builder", "build_obs"):
            # A jump starts an episode, but RLGym.set_state doesn't reset the components: a time
            # limit would keep counting. This is the moment reset() does it, before the obs.
            self._jumping = False
            self._reset_components()
        if (component, method) == ("transition_engine", "step"):
            function = partial(self._step_engine, function)
        return self._control.call(component, method, function, args, kwargs)

    def _step_engine(self, step: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Step the engine, and remember what it received: controllers may have changed it."""
        self._engine_actions = args[0] if args else kwargs.get("actions")
        return step(*args, **kwargs)

    def _reset_components(self) -> None:
        env = self.env
        for component in (env.obs_builder, env.action_parser, env.termination_cond, env.truncation_cond, env.reward_fn):
            if component is not None:
                component.reset(env.agents, env.state, env.shared_info)

    def _start_episode(
        self, started_by: StartedBy, continues_from: dict[str, int] | None, obs: dict[AgentID, ObsType]
    ) -> None:
        self._episode += 1
        self._t = 0
        self._running = True
        self._last_reason = "stopped"
        self._engine_actions = None  # some envs step once inside reset()
        self._agents = [self._names.key(agent) for agent in self.env.agents]
        start = EpisodeStart(self.run, self._episode, started_by, continues_from, list(self._agents))
        self._emit("episode_start", asdict(start))
        for channel in list(self._observers):
            self._call(channel, lambda observer: observer.on_episode_start(start))
        self._observe(obs, None, None, None, None)

    def _end_episode(self, reason: EndReason) -> None:
        if not self._running:
            return
        self._running = False
        end = EpisodeEnd(self.run, self._episode, reason, self._t)
        for channel in list(self._observers):
            self._call(channel, lambda observer: observer.on_episode_end(end))
        self._emit("episode_end", asdict(end))

    def _update_agents(self) -> None:
        before, self._agents = self._agents, [self._names.key(agent) for agent in self.env.agents]
        position = {"run": self.run, "episode": self._episode, "t": self._t}
        for agent in self._agents:
            if agent not in before:
                self._emit("agent_joined", {**position, "agent": agent})
        for agent in before:
            if agent not in self._agents:
                self._emit("agent_left", {**position, "agent": agent})

    def _observe(
        self,
        obs: dict[AgentID, ObsType],
        actions: dict[AgentID, ActionType] | None,
        rewards: dict[AgentID, RewardType] | None,
        terminated: dict[AgentID, bool] | None,
        truncated: dict[AgentID, bool] | None,
    ) -> None:
        changes = self._control.take_changes()
        step = StepContext(
            run=self.run,
            episode=self._episode,
            t=self._t,
            agents=list(self._agents),
            agent_ids={self._names.key(agent): agent for agent in self.env.agents},
            state=self.env.state,
            codec=self._codec,
            obs=self._by_key(obs) or {},
            actions=self._by_key(actions),
            engine_actions=self._by_key(self._engine_actions),
            rewards=self._by_key(rewards),
            terminated=self._by_key(terminated),
            truncated=self._by_key(truncated),
            shared_info=self.env.shared_info,
            control={"agents": changes.agents, "global": changes.shared} if changes else None,
        )
        channels: dict[str, Any] = {}
        for channel in list(self._observers):
            collected = self._call(channel, partial(self._collect, channel, step))
            if collected is not None:
                channels[channel] = collected
        formats = self._formats.to_announce()
        if formats is not None:
            self._emit("channels", formats)
        self._emit("step", {"run": self.run, "episode": self._episode, "t": self._t, "channels": channels})

    def _collect(self, channel: str, step: StepContext, observer: Observer) -> dict[str, dict[str, Any]] | None:
        collected: Any = observer.collect(step)
        if collected is None:
            return None
        parts = _parts(collected, step)

        def drop(value: Any) -> None:
            if channel not in self._not_plain:
                self._not_plain.add(channel)
                kind = describe_type(value)
                _log.warning("%s: %s can't be recorded without a converter, null is stored", channel, kind)

        values = to_plain(parts, drop)
        self._formats.update(channel, observer, values)
        return values

    def _call(self, channel: str, function: Callable[[Observer], Any]) -> Any:
        """Call an observer, and turn it off if it fails."""
        observer = self._observers[channel]
        try:
            return function(observer)
        except Exception as error:
            _log.exception("%s failed and was turned off", channel)
            del self._observers[channel]
            self._formats.remove(channel)  # probe_disabled already says it is gone
            try:
                observer.close()
            except Exception:
                _log.exception("%s failed to close", channel)
            self._emit("probe_disabled", {"probe": channel, "error": f"{type(error).__name__}: {error}"})
            return None

    def _controller_failed(self, id: str, error: Exception) -> None:
        self._emit("probe_disabled", {"probe": id, "error": f"{type(error).__name__}: {error}"})

    def _by_key(self, values: Mapping[AgentID, Any] | None) -> dict[str, Any] | None:
        return None if values is None else self._names.by_key(values)


def _parts(collected: Any, step: StepContext) -> dict[str, dict[str, Any]]:
    if not isinstance(collected, Collected):
        raise TypeError(f"collect must return a Collected or None, not {type(collected).__name__}")
    values = cast(Collected[Any, Any], collected)
    parts: dict[str, Any] = {"agents": values.agents, "global": values.shared}
    for name, part in (("agents", values.agents), ("shared", values.shared)):
        if part is not None and not isinstance(part, dict):
            raise TypeError(f'the "{name}" of a Collected must be a dict')
    unknown = [agent for agent in values.agents or {} if agent not in step.agents]
    if unknown:
        raise ValueError(f"collect returned agents that aren't in the env: {', '.join(map(str, unknown))}")
    return {name: part for name, part in parts.items() if part is not None}
