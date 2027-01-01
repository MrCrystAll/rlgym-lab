"""Controllers: how a plugin changes what happens in an env, in the sandbox (ADR 008).

They are described in ``docs/specs/controller-api.md``.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from rlgym.api import RLGym
from rlgym_lab.core.codec import StateCodec

Overrides = Mapping[str, Any] | None
"""New values by agent, or by argument. What isn't in it stays as it is, and None changes nothing."""


@dataclass(frozen=True)
class HookContext:
    """Where a hook is called, and on what.

    :param component: the component, by its attribute in ``RLGym``, such as ``obs_builder``.
    :param method: the method of the component, such as ``build_obs``.
    :param original: the value before any controller changed it.
    :param agents: the agents this controller was given, among those in the env now.
    :param episode: the episode's index in the run.
    :param t: the index of the step being made, 0 while the episode starts.
    :param codec: what turns the state into plain data, or None if the env has no codec.
    :param env: the user's env.
    """

    component: str
    method: str
    original: Any
    agents: list[str]
    episode: int
    t: int
    codec: StateCodec[Any, Any] | None
    env: RLGym[Any, Any, Any, Any, Any, Any, Any, Any]

    @property
    def state(self) -> Any:
        """The state of the engine. It is not known yet while the first episode starts."""
        return self.env.state

    @property
    def shared_info(self) -> dict[str, Any]:
        """The env's shared info. What the env stores by agent uses RLGym's own ids."""
        return self.env.shared_info


class Controller:
    """Changes what passes between the components of an env. Every method is optional.

    - A hook returns only what it changes, such as ``{"blue-0": new_obs}``, or None.
    - It returns **new values**. It must not change those it receives, since the env may keep them.
      A state is the exception: it may be changed in place, then returned.
    - Agents are named by their text keys, as in messages.
    - When several controllers change the same value, each receives what the previous one returned.
      ``ctx.original`` is the value before all of them.

    Everything a controller changes is recorded in ``core.control``. One that raises an error, or
    changes an agent it wasn't given, is turned off with a warning, and the env keeps running.
    """

    def reset(self) -> None:
        """Called before each new episode, and before any hook of it. Forget the previous one here."""

    def close(self) -> None:
        """Called once, when the env closes or the controller is turned off."""

    def before(self, ctx: HookContext, args: dict[str, Any]) -> Overrides:
        """Called before every method of every component.

        :param ctx: which method, and where.
        :type ctx: HookContext
        :param args: its arguments, by the name they have in ``rlgym.api``.
        :type args: dict[str, Any]
        :return: the arguments to change. Those that hold a value for each agent are completed: only
            the agents to change are needed.
        :rtype: Mapping[str, Any] | None
        """
        return None

    def after(self, ctx: HookContext, args: dict[str, Any], result: Any) -> Any:
        """Called after every method of every component.

        :param ctx: which method, and where.
        :type ctx: HookContext
        :param args: the arguments it received.
        :type args: dict[str, Any]
        :param result: what it returned. For ``state_mutator.apply``, the state it changed.
        :type result: Any
        :return: the new result, or None to keep it. If it holds a value for each agent, only the
            agents to change are needed.
        :rtype: Any
        """
        return None

    def on_reset_state(self, ctx: HookContext, state: Any) -> Any:
        """Change the state an episode starts from, after the state mutator.

        :param ctx: where it is called.
        :type ctx: HookContext
        :param state: the state.
        :type state: Any
        :return: the same state changed, a new one, or None to keep it.
        :rtype: Any
        """
        return None

    def on_obs(self, ctx: HookContext, obs: dict[str, Any]) -> Overrides:
        """Change what the agents see.

        :param ctx: where it is called.
        :type ctx: HookContext
        :param obs: the obs of each agent.
        :type obs: dict[str, Any]
        :return: the obs to change.
        :rtype: Mapping[str, Any] | None
        """
        return None

    def on_actions(self, ctx: HookContext, actions: dict[str, Any]) -> Overrides:
        """Change what the policy chose, before the action parser.

        :param ctx: where it is called.
        :type ctx: HookContext
        :param actions: the action of each agent.
        :type actions: dict[str, Any]
        :return: the actions to change.
        :rtype: Mapping[str, Any] | None
        """
        return None

    def on_engine_actions(self, ctx: HookContext, engine_actions: dict[str, Any]) -> Overrides:
        """Change what the engine receives, after the action parser.

        :param ctx: where it is called.
        :type ctx: HookContext
        :param engine_actions: the engine action of each agent.
        :type engine_actions: dict[str, Any]
        :return: the engine actions to change.
        :rtype: Mapping[str, Any] | None
        """
        return None

    def on_done(self, ctx: HookContext, done: dict[str, bool]) -> Overrides:
        """Change which agents are done. It is called for each condition.

        :param ctx: where it is called. Its ``component`` is ``termination_cond`` or ``truncation_cond``.
        :type ctx: HookContext
        :param done: whether each agent is done.
        :type done: dict[str, bool]
        :return: the values to change.
        :rtype: Mapping[str, bool] | None
        """
        return None

    def on_rewards(self, ctx: HookContext, rewards: dict[str, Any]) -> Overrides:
        """Change the rewards.

        :param ctx: where it is called.
        :type ctx: HookContext
        :param rewards: the reward of each agent, in whatever format the env uses.
        :type rewards: dict[str, Any]
        :return: the rewards to change.
        :rtype: Mapping[str, Any] | None
        """
        return None

    def on_shared_info(self, ctx: HookContext, shared_info: dict[str, Any]) -> dict[str, Any] | None:
        """Change the shared info, each time its provider returns one.

        :param ctx: where it is called. Its ``method`` is ``create``, ``set_state`` or ``step``.
        :type ctx: HookContext
        :param shared_info: the shared info. The env uses RLGym's own ids in it.
        :type shared_info: dict[str, Any]
        :return: the whole new shared info, or None to keep it.
        :rtype: dict[str, Any] | None
        """
        return None


@dataclass(frozen=True)
class LoadedController:
    """A controller, and the agents it may change.

    :param controller: the controller.
    :param agents: the names of the agents, or None for all.
    """

    controller: Controller
    agents: list[str] | None = None
