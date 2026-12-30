"""Observers: how a plugin sees what happens in an env (ADR 008).

They are described in ``docs/specs/observers.md``.
"""

from dataclasses import dataclass
from typing import Any, Literal

from rlgym_lab.core.codec import StateCodec

StartedBy = Literal["reset", "set_state"]
EndReason = Literal["terminated", "truncated", "set_state", "stopped"]


@dataclass(frozen=True)
class EpisodeStart:
    """An episode that starts.

    :param run: the run it is part of.
    :param episode: its index in the run.
    :param started_by: ``set_state`` when it is a jump from another episode.
    :param continues_from: the ``episode`` and ``t`` it jumped from, or None.
    :param agents: the agents at the start.
    """

    run: str
    episode: int
    started_by: StartedBy
    continues_from: dict[str, int] | None
    agents: list[str]


@dataclass(frozen=True)
class EpisodeEnd:
    """An episode that ends.

    :param run: the run it is part of.
    :param episode: its index in the run.
    :param reason: why it ended. ``stopped`` when it was cut before its end.
    :param length: its number of steps.
    """

    run: str
    episode: int
    reason: EndReason
    length: int


@dataclass(frozen=True)
class StepContext:
    """What happened in one step. Every dict is keyed by agent, except ``shared_info``.

    At ``t = 0``, an episode has a state and obs, but nothing was done yet: the fields that depend
    on actions are None.

    :param run: the run.
    :param episode: the episode's index in the run.
    :param t: the step's index in the episode.
    :param agents: the agents present after the step.
    :param state: the env's state after the step. The engine may change it at the next one.
    :param codec: what turns the state into plain data, or None if the env has no codec.
    :param obs: the obs built from this state.
    :param actions: what the policy chose.
    :param engine_actions: what the action parser made of it.
    :param rewards: the rewards, in whatever format the env uses.
    :param terminated: whether each agent's episode reached its end.
    :param truncated: whether each agent's episode was cut short.
    :param shared_info: the env's shared info.
    """

    run: str
    episode: int
    t: int
    agents: list[str]
    state: Any
    codec: StateCodec[Any, Any] | None
    obs: dict[str, Any]
    actions: dict[str, Any] | None
    engine_actions: dict[str, Any] | None
    rewards: dict[str, Any] | None
    terminated: dict[str, bool] | None
    truncated: dict[str, bool] | None
    shared_info: dict[str, Any]


class Observer:
    """Sees every step of an env, and never changes anything. Every method is optional.

    An observer that raises an error is turned off with a warning, and the env keeps running.
    """

    def on_run_start(self, run: str) -> None:
        """Called once, before the first episode.

        :param run: the run's id.
        :type run: str
        """

    def on_episode_start(self, episode: EpisodeStart) -> None:
        """Called before the first :meth:`collect` of an episode.

        :param episode: the episode.
        :type episode: EpisodeStart
        """

    def collect(self, step: StepContext) -> dict[str, dict[str, Any]] | None:
        """Choose what to record of a step. It runs at every step, in the env, so keep it cheap.

        :param step: what happened, starting with ``t = 0``.
        :type step: StepContext
        :return: plain values, with the ones of each agent under ``agents`` and the others under
            ``global``. None to record nothing.
        :rtype: dict[str, dict[str, Any]] | None
        """
        return None

    def on_episode_end(self, episode: EpisodeEnd) -> None:
        """Called after the last :meth:`collect` of an episode.

        :param episode: the episode.
        :type episode: EpisodeEnd
        """

    def close(self) -> None:
        """Called once, when the env closes or the observer is turned off."""
