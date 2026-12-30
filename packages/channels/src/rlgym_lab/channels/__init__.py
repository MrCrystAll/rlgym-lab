"""The built-in channels of rlgym-lab, described in ``docs/specs/trajectory-schema.md``.

They only use what any other plugin can: the :class:`~rlgym_lab.core.observer.Observer` class and
the step it receives.
"""

import logging
from typing import Any, cast

from rlgym_lab.core.formats import Format
from rlgym_lab.core.observer import Observer, StepContext
from rlgym_lab.core.plain import NotPlainError, to_plain

_log = logging.getLogger(__name__)

Collected = dict[str, dict[str, Any]]


class State(Observer):
    """``core.state``: the state, through the env's codec. Nothing if the env has none."""

    def collect(self, step: StepContext) -> Collected | None:
        """Record the state."""
        return None if step.codec is None else {"global": {"state": step.codec.dump(step.state)}}

    def formats(self, step: StepContext) -> dict[str, Format] | None:
        """Name the codec: it has the schema of the state."""
        return None if step.codec is None else {"global": {"state": f"codec:{step.codec.id}@{step.codec.version}"}}


class Obs(Observer):
    """``core.obs``: the obs of each agent, built from this step's state."""

    def collect(self, step: StepContext) -> Collected:
        """Record the obs."""
        return {"agents": {agent: step.obs.get(agent) for agent in step.agents}}


class Actions(Observer):
    """``core.actions``: what the policy chose for each agent, and what the action parser made of it."""

    def collect(self, step: StepContext) -> Collected:
        """Record both actions."""
        actions, engine_actions = step.actions or {}, step.engine_actions or {}
        return {
            "agents": {
                agent: {"action": actions.get(agent), "engine_action": engine_actions.get(agent)}
                for agent in step.agents
            }
        }


class Rewards(Observer):
    """``core.rewards``: the reward of each agent, in whatever format the env uses."""

    def collect(self, step: StepContext) -> Collected:
        """Record the rewards."""
        rewards = step.rewards or {}
        return {"agents": {agent: rewards.get(agent) for agent in step.agents}}


class Done(Observer):
    """``core.done``: whether each agent is terminated or truncated."""

    def collect(self, step: StepContext) -> Collected:
        """Record both."""
        terminated, truncated = step.terminated or {}, step.truncated or {}
        return {
            "agents": {
                agent: {"terminated": terminated.get(agent), "truncated": truncated.get(agent)} for agent in step.agents
            }
        }


class RewardComponents(Observer):
    """``core.reward_components``: the parts of each agent's reward.

    They come from ``shared_info["Rewards"]``, in the Void-Logging format: for each agent, a flat
    dict such as ``{"Touch": 0.1, "Touch/Weight": 0.02}``. Nothing if the env doesn't have it.
    """

    def collect(self, step: StepContext) -> Collected | None:
        """Record the parts of the rewards."""
        rewards = step.shared_info.get("Rewards")
        if not isinstance(rewards, dict):
            return None
        if step.rewards is None:  # what is there comes from the episode before
            return {"agents": dict.fromkeys(step.agents)}
        parts = cast(dict[Any, dict[str, Any]], rewards)
        return {
            "agents": {
                agent: {name: float(value) for name, value in parts.get(step.agent_ids[agent], {}).items()}
                for agent in step.agents
            }
        }

    def formats(self, step: StepContext) -> dict[str, Format]:
        """The parts may differ at each step."""
        return {"agents": "map<str,float64>"}


class SharedInfo(Observer):
    """``core.shared_info``: all of the env's shared info, except what can't be saved."""

    def __init__(self) -> None:
        self._skipped: set[str] = set()

    def collect(self, step: StepContext) -> Collected:
        """Record the shared info."""
        return {"global": self._keep(step.shared_info, {id: agent for agent, id in step.agent_ids.items()}, "")}

    def formats(self, step: StepContext) -> dict[str, Format]:
        """The env can put anything in it, and change it at any step."""
        return {"global": "any"}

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
