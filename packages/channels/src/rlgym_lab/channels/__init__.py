"""The built-in channels of rlgym-lab, described in ``docs/specs/trajectory-schema.md``.

They only use what any other plugin can: the :class:`~rlgym_lab.core.observer.Observer` class and
the step it receives.
"""

import logging
from typing import Any, TypedDict, cast

from rlgym_lab.core.observer import (
    Collected,
    EncodedState,
    EnvAction,
    EnvEngineAction,
    EnvObs,
    EnvReward,
    Observer,
    StepContext,
)
from rlgym_lab.core.plain import NotPlainError, to_plain

_log = logging.getLogger(__name__)


class StateValues(TypedDict):
    """The values of ``core.state``."""

    state: EncodedState


class ActionValues(TypedDict):
    """The values of ``core.actions``, for one agent."""

    action: EnvAction
    engine_action: EnvEngineAction


class DoneValues(TypedDict):
    """The values of ``core.done``, for one agent. They are None at ``t = 0``."""

    terminated: bool | None
    truncated: bool | None


class State(Observer):
    """``core.state``: the state, through the env's codec. Nothing if the env has none."""

    def collect(self, step: StepContext) -> Collected[None, StateValues] | None:
        """Record the state."""
        return None if step.codec is None else Collected(shared={"state": step.codec.dump(step.state)})


class Obs(Observer):
    """``core.obs``: the obs of each agent, built from this step's state."""

    def collect(self, step: StepContext) -> Collected[EnvObs, None]:
        """Record the obs."""
        return Collected(agents={agent: step.obs.get(agent) for agent in step.agents})


class Actions(Observer):
    """``core.actions``: what the policy chose for each agent, and what the action parser made of it."""

    def collect(self, step: StepContext) -> Collected[ActionValues, None]:
        """Record both actions."""
        actions, engine_actions = step.actions or {}, step.engine_actions or {}
        return Collected(
            agents={
                agent: {"action": actions.get(agent), "engine_action": engine_actions.get(agent)}
                for agent in step.agents
            }
        )


class Rewards(Observer):
    """``core.rewards``: the reward of each agent, in whatever format the env uses."""

    def collect(self, step: StepContext) -> Collected[EnvReward, None]:
        """Record the rewards."""
        rewards = step.rewards or {}
        return Collected(agents={agent: rewards.get(agent) for agent in step.agents})


class Done(Observer):
    """``core.done``: whether each agent is terminated or truncated."""

    def collect(self, step: StepContext) -> Collected[DoneValues, None]:
        """Record both."""
        terminated, truncated = step.terminated or {}, step.truncated or {}
        return Collected(
            agents={
                agent: {"terminated": terminated.get(agent), "truncated": truncated.get(agent)} for agent in step.agents
            }
        )


class RewardComponents(Observer):
    """``core.reward_components``: the parts of each agent's reward.

    They come from ``shared_info["Rewards"]``, in the Void-Logging format: for each agent, a flat
    dict such as ``{"Touch": 0.1, "Touch/Weight": 0.02}``. Nothing if the env doesn't have it.
    """

    def collect(self, step: StepContext) -> Collected[dict[str, float] | None, None] | None:
        """Record the parts of the rewards."""
        rewards = step.shared_info.get("Rewards")
        if not isinstance(rewards, dict):
            return None
        if step.rewards is None:  # what is there comes from the episode before
            return Collected(agents=dict.fromkeys(step.agents))
        parts = cast(dict[Any, dict[str, Any]], rewards)
        return Collected(
            agents={
                agent: {name: float(value) for name, value in parts.get(step.agent_ids[agent], {}).items()}
                for agent in step.agents
            }
        )


class SharedInfo(Observer):
    """``core.shared_info``: all of the env's shared info, except what can't be saved."""

    def __init__(self) -> None:
        self._skipped: set[str] = set()

    def collect(self, step: StepContext) -> Collected[None, dict[str, Any]]:
        """Record the shared info."""
        return Collected(shared=self._keep(step.shared_info, {id: agent for agent, id in step.agent_ids.items()}, ""))

    def _keep(self, values: dict[Any, Any], agents: dict[Any, str], path: str) -> dict[str, Any]:
        kept: dict[str, Any] = {}
        for key, value in values.items():
            name = key if isinstance(key, str) else agents.get(key)
            where = f"{path}{key if name is None else name}"
            if name is None:
                self._skip(where, "its key is not text")
            elif isinstance(value, dict):
                kept[name] = self._keep(cast(dict[Any, Any], value), agents, f"{where}/")
            else:
                try:
                    kept[name] = to_plain(value)
                except NotPlainError as error:
                    self._skip(where, str(error))
        return kept

    def _skip(self, where: str, reason: str) -> None:
        if where not in self._skipped:
            self._skipped.add(where)
            _log.warning("core.shared_info: %s is not recorded, because %s", where, reason)


class Control(Observer):
    """``core.control``: what controllers changed, and ``alter_state``. Nothing at a step where nothing was changed.

    For each value, by its name: ``original``, ``final``, and ``by``, who changed it. A value that
    can't be saved is left out, but ``by`` always stays.
    """

    def collect(self, step: StepContext) -> Collected[dict[str, Any], dict[str, Any]] | None:
        """Record the changes."""
        if step.control is None:
            return None
        return Collected(agents=step.control["agents"] or None, shared=step.control["global"] or None)
