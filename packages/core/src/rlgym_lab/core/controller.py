"""Controllers: how a plugin changes what happens in an env, in the sandbox (ADR 008).

They are described in ``docs/specs/controller-api.md``.
"""

import copy
import logging
from collections.abc import Iterable, Mapping
from typing import Any, cast

from rlgym.api import RLGym
from rlgym_lab.core.agent_names import AgentNames
from rlgym_lab.core.codec import StateCodec

_log = logging.getLogger(__name__)

Overrides = Mapping[str, Any] | None
"""New values by agent, or by argument. What isn't in it stays as it is, and None changes nothing."""

Key = tuple[str | None, str | None]  # a changed value: its argument, or None for the result, and its agent

# The shortcuts, by component and method. One that is called before also has the argument it changes.
_BEFORE: dict[tuple[str, str], tuple[str, str]] = {("action_parser", "parse_actions"): ("on_actions", "actions")}
_AFTER: dict[tuple[str, str], str] = {
    ("state_mutator", "apply"): "on_reset_state",
    ("obs_builder", "build_obs"): "on_obs",
    ("action_parser", "parse_actions"): "on_engine_actions",
    ("termination_cond", "is_done"): "on_done",
    ("truncation_cond", "is_done"): "on_done",
    ("reward_fn", "get_rewards"): "on_rewards",
    ("shared_info_provider", "create"): "on_shared_info",
    ("shared_info_provider", "set_state"): "on_shared_info",
    ("shared_info_provider", "step"): "on_shared_info",
}

ARGUMENTS_BY_AGENT = {"actions", "is_terminated", "is_truncated"}
"""The arguments that hold a value for each agent."""

METHODS_BY_AGENT = {"build_obs", "parse_actions", "is_done", "get_rewards"}
"""The methods that return a value for each agent."""


class HookContext:
    """Where a hook is called, and on what. A controller made of others passes it on to them.

    :param component: the component, by its attribute in ``RLGym``, such as ``obs_builder``.
    :type component: str
    :param method: the method of the component, such as ``build_obs``.
    :type method: str
    :param original: the value before any controller changed it: the arguments in ``before``, the
        result in ``after``, and the value itself in a shortcut.
    :type original: Any
    :param episode: the episode's index in the run.
    :type episode: int
    :param t: the index of the step being made, 0 while the episode starts.
    :type t: int
    :param env: the user's env.
    :type env: RLGym
    :param codec: what turns the state into plain data, or None if the env has no codec.
    :type codec: StateCodec | None
    :param names: the names of the agents.
    :type names: AgentNames
    """

    def __init__(
        self,
        component: str,
        method: str,
        original: Any,
        episode: int,
        t: int,
        env: RLGym[Any, Any, Any, Any, Any, Any, Any, Any],
        codec: StateCodec[Any, Any] | None,
        names: AgentNames,
    ) -> None:
        self.component = component
        self.method = method
        self.original = original
        self.episode = episode
        self.t = t
        self.env = env
        self.codec = codec
        self.credits: list[tuple[Key, str]] = []  # who changed what, shared by the copies
        self.failures: list[tuple[str, Exception]] = []  # who was turned off, shared as well
        self._names = names
        self._limit: frozenset[str] | None = None

    @property
    def agents(self) -> list[str]:
        """The agents this controller may change, among those in the env now."""
        return [agent for agent in self._all_agents() if self._limit is None or agent in self._limit]

    @property
    def state(self) -> Any:
        """The state of the engine. It is not known yet while the first episode starts."""
        return self.env.state

    @property
    def shared_info(self) -> dict[str, Any]:
        """The env's shared info. What the env stores by agent uses RLGym's own ids."""
        return self.env.shared_info

    def limited_to(self, agents: Iterable[str] | None) -> "HookContext":
        """The same context, for a controller that may only change some of the agents.

        :param agents: the names of the agents, or None for no other limit.
        :type agents: Iterable[str] | None
        :return: the context to give to this controller.
        :rtype: HookContext
        """
        if agents is None:
            return self
        new = copy.copy(self)
        new._limit = frozenset(agents) if self._limit is None else self._limit.intersection(agents)
        return new

    def with_original(self, original: Any) -> "HookContext":
        """The same context, with another original value.

        :param original: the value.
        :type original: Any
        :return: the context.
        :rtype: HookContext
        """
        new = copy.copy(self)
        new.original = original
        return new

    def merge_args(self, args: Mapping[str, Any], overrides: Overrides) -> dict[str, Any]:
        """Apply what a ``before`` returned.

        :param args: the arguments, which are not changed.
        :type args: Mapping[str, Any]
        :param overrides: what it returned.
        :type overrides: Mapping[str, Any] | None
        :return: the new arguments.
        :rtype: dict[str, Any]
        """
        merged = dict(args)
        for name, value in (overrides or {}).items():
            merged[name] = {**merged.get(name, {}), **value} if name in ARGUMENTS_BY_AGENT else value
        return merged

    def merge_result(self, result: Any, override: Any) -> Any:
        """Apply what an ``after`` returned.

        :param result: the result, which is not changed.
        :type result: Any
        :param override: what it returned.
        :type override: Any
        :return: the new result.
        :rtype: Any
        """
        if override is None:
            return result
        if self.method not in METHODS_BY_AGENT:
            return override
        merged: dict[str, Any] = {**(result or {}), **override}
        return merged

    def check_args(self, args: Mapping[str, Any], overrides: Any) -> list[Key]:
        """Check what a ``before`` returned.

        :param args: the arguments it received.
        :type args: Mapping[str, Any]
        :param overrides: what it returned.
        :type overrides: Any
        :return: what it changes.
        :rtype: list[Key]
        :raises TypeError: if it isn't a dict.
        :raises ValueError: if it changes something it can't.
        """
        if overrides is None:
            return []
        if not isinstance(overrides, Mapping):
            raise TypeError(f"before returns a dict with the arguments to change, not {type(overrides).__name__}")
        keys: list[Key] = []
        for name, value in cast(Mapping[str, Any], overrides).items():
            if name not in args:
                raise ValueError(f"{self.component}.{self.method} has no argument {name}")
            if name in ARGUMENTS_BY_AGENT:
                keys += [(name, agent) for agent in self._check_agents(args[name], value)]
            else:
                keys.append((name, None))
        return keys

    def check_result(self, result: Any, override: Any) -> list[Key]:
        """Check what an ``after`` returned.

        :param result: the result it received.
        :type result: Any
        :param override: what it returned.
        :type override: Any
        :return: what it changes.
        :rtype: list[Key]
        :raises TypeError: if it should be a dict and isn't.
        :raises ValueError: if it changes something it can't.
        """
        if override is None:
            return []
        if self.method in METHODS_BY_AGENT:
            return [(None, agent) for agent in self._check_agents(result, override)]
        if result is None:
            raise ValueError(f"{self.component}.{self.method} returns nothing, so there is nothing to change")
        return [(None, None)]

    def _all_agents(self) -> list[str]:
        try:
            return [self._names.key(agent) for agent in self.env.agents]
        except Exception:  # some engines don't know them before the first state
            return []

    def _check_agents(self, values: Mapping[str, Any], overrides: Any) -> list[str]:
        if not isinstance(overrides, Mapping):
            raise TypeError(f"a hook returns a dict with the agents to change, not {type(overrides).__name__}")
        agents = list(cast(Mapping[str, Any], overrides))
        for agent in agents:
            if agent not in values and agent not in self._all_agents():
                raise ValueError(f"there is no agent {agent}")
            if self._limit is not None and agent not in self._limit:
                raise ValueError(f"it changed the agent {agent}, which it wasn't given")
        return agents


class Controller:
    """Changes what passes between the components of an env. Every method is optional.

    - A hook returns only what it changes, such as ``{"blue-0": new_obs}``, or None.
    - It returns **new values**. It must not change those it receives, since the env may keep them.
      The state in :meth:`on_reset_state` is the exception: it may be changed in place, then returned.
    - Agents are named by their text keys, as in messages.

    The env has one controller. To use several, give them to one that decides what to do with them:
    :class:`ControllerChain` calls them in order, and you can write your own. It only has to call
    their methods, ``reset`` and ``close`` included:

    .. code-block:: python

        class TakeTurns(Controller):
            def __init__(self, first, second):
                self.controllers = [first, second]

            def after(self, ctx, args, result):
                return self.controllers[ctx.episode % 2].after(ctx, args, result)

    Everything a controller changes is recorded in ``core.control``.
    """

    def reset(self) -> None:
        """Called before each new episode, and before any hook of it. Forget the previous one here."""

    def close(self) -> None:
        """Called once, when the env closes or the controller is turned off."""

    def before(self, ctx: HookContext, args: dict[str, Any]) -> Overrides:
        """Called before every method of every component. By default, it calls the shortcut for this method.

        A controller that has its own ``before`` and also uses ``on_actions`` calls ``super().before``.

        :param ctx: which method, and where.
        :type ctx: HookContext
        :param args: its arguments, by the name they have in ``rlgym.api``.
        :type args: dict[str, Any]
        :return: the arguments to change. Those that hold a value for each agent are completed: only
            the agents to change are needed.
        :rtype: Mapping[str, Any] | None
        """
        hook, argument = _BEFORE.get((ctx.component, ctx.method), ("", ""))
        if not hook or getattr(type(self), hook) is getattr(Controller, hook):
            return None
        value = getattr(self, hook)(ctx.with_original(ctx.original[argument]), args[argument])
        return None if value is None else {argument: value}

    def after(self, ctx: HookContext, args: dict[str, Any], result: Any) -> Any:
        """Called after every method of every component. By default, it calls the shortcut for this method.

        A controller that has its own ``after`` and also uses shortcuts calls ``super().after``.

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
        hook = _AFTER.get((ctx.component, ctx.method), "")
        return getattr(self, hook)(ctx, result) if hook else None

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


class NamedController(Controller):
    """A controller with an id, which is credited for its changes in ``core.control``.

    If it raises an error, or changes an agent it wasn't given, it is turned off with a warning, and
    the env keeps running. Nothing it changed in that call is kept.

    :param id: its id.
    :type id: str
    :param controller: the controller.
    :type controller: Controller
    :param agents: the names of the agents it may change, or None for all.
    :type agents: Iterable[str] | None
    """

    def __init__(self, id: str, controller: Controller, agents: Iterable[str] | None = None) -> None:
        self.id = id
        self.agents = None if agents is None else frozenset(agents)
        self._controller: Controller | None = controller
        self._failure: Exception | None = None  # of a reset, until a hook can report it

    def reset(self) -> None:
        """Reset the controller."""
        if self._controller is not None:
            try:
                self._controller.reset()
            except Exception as error:
                self._failure = error

    def close(self) -> None:
        """Close the controller."""
        controller, self._controller = self._controller, None
        if controller is not None:
            try:
                controller.close()
            except Exception:
                _log.exception("the controller %s failed to close", self.id)

    def before(self, ctx: HookContext, args: dict[str, Any]) -> Overrides:
        """Call the controller's own ``before``."""
        if self._controller is None:
            return None
        ctx, mark = ctx.limited_to(self.agents), len(ctx.credits)
        try:
            self._raise_failure()
            # A copy, so that removing an agent from the dict by mistake changes nothing.
            shown = {name: dict(args[name]) if name in ARGUMENTS_BY_AGENT else args[name] for name in args}
            overrides = self._controller.before(ctx, shown)
            ctx.credits += [(key, self.id) for key in ctx.check_args(args, overrides)]
            return overrides
        except Exception as error:
            return self._turn_off(ctx, mark, error)

    def after(self, ctx: HookContext, args: dict[str, Any], result: Any) -> Any:
        """Call the controller's own ``after``."""
        if self._controller is None:
            return None
        ctx, mark = ctx.limited_to(self.agents), len(ctx.credits)
        try:
            self._raise_failure()
            shown = dict(result) if ctx.method in METHODS_BY_AGENT else result
            override = self._controller.after(ctx, args, shown)
            ctx.credits += [(key, self.id) for key in ctx.check_result(result, override)]
            return override
        except Exception as error:
            return self._turn_off(ctx, mark, error)

    def _raise_failure(self) -> None:
        if self._failure is not None:
            raise self._failure

    def _turn_off(self, ctx: HookContext, mark: int, error: Exception) -> None:
        _log.error("the controller %s failed and was turned off", self.id, exc_info=error)
        del ctx.credits[mark:]  # nor those of the controllers inside it
        ctx.failures.append((self.id, error))
        self.close()


class ControllerChain(Controller):
    """Calls several controllers in order. Each receives what the previous one returned.

    :param controllers: the controllers. Use :class:`NamedController` for those that should be
        credited for their changes, and that may fail without stopping the others.
    :type controllers: Iterable[Controller]
    """

    def __init__(self, controllers: Iterable[Controller]) -> None:
        self.controllers = list(controllers)

    def reset(self) -> None:
        """Reset them all."""
        for controller in self.controllers:
            controller.reset()

    def close(self) -> None:
        """Close them all."""
        for controller in self.controllers:
            controller.close()

    def before(self, ctx: HookContext, args: dict[str, Any]) -> Overrides:
        """Call each ``before``, with the arguments the previous ones changed."""
        changed: dict[str, Any] = {}
        for controller in self.controllers:
            overrides = controller.before(ctx, args)
            if overrides:
                args, changed = ctx.merge_args(args, overrides), ctx.merge_args(changed, overrides)
        return changed or None

    def after(self, ctx: HookContext, args: dict[str, Any], result: Any) -> Any:
        """Call each ``after``, with the result the previous ones changed."""
        changed: Any = None
        for controller in self.controllers:
            override = controller.after(ctx, args, result)
            if override is not None:
                result, changed = ctx.merge_result(result, override), ctx.merge_result(changed, override)
        return changed
