"""Calls the controller around each call of an env to its components, and keeps what it changed."""

import logging
from collections.abc import Callable
from typing import Any, cast

from rlgym.api import RLGym
from rlgym_lab.core.agent_names import AgentNames
from rlgym_lab.core.codec import StateCodec
from rlgym_lab.core.controller import ARGUMENTS_BY_AGENT, METHODS_BY_AGENT, Controller, HookContext, Key
from rlgym_lab.core.plain import is_array, to_plain

_log = logging.getLogger(__name__)

Call = tuple[str, str]  # a component and its method

# The arguments of each method, in order, as in rlgym.api.
_ARGUMENTS: dict[Call, tuple[str, ...]] = {
    ("state_mutator", "apply"): ("state", "shared_info"),
    ("obs_builder", "reset"): ("agents", "initial_state", "shared_info"),
    ("obs_builder", "build_obs"): ("agents", "state", "shared_info"),
    ("action_parser", "reset"): ("agents", "initial_state", "shared_info"),
    ("action_parser", "parse_actions"): ("actions", "state", "shared_info"),
    ("transition_engine", "step"): ("actions", "shared_info"),
    ("transition_engine", "set_state"): ("desired_state", "shared_info"),
    ("transition_engine", "create_base_state"): (),
    ("termination_cond", "reset"): ("agents", "initial_state", "shared_info"),
    ("termination_cond", "is_done"): ("agents", "state", "shared_info"),
    ("truncation_cond", "reset"): ("agents", "initial_state", "shared_info"),
    ("truncation_cond", "is_done"): ("agents", "state", "shared_info"),
    ("reward_fn", "reset"): ("agents", "initial_state", "shared_info"),
    ("reward_fn", "get_rewards"): ("agents", "state", "is_terminated", "is_truncated", "shared_info"),
    ("shared_info_provider", "create"): ("shared_info",),
    ("shared_info_provider", "set_state"): ("agents", "initial_state", "shared_info"),
    ("shared_info_provider", "step"): ("agents", "state", "shared_info"),
    ("renderer", "render"): ("state", "shared_info"),
}

_STATES = {"state", "initial_state", "desired_state"}  # arguments
_RESULT_STATE = {"apply", "step", "set_state", "create_base_state"}  # of the engine and the mutator

# How core.control names a change. The others are named after the call, such as "obs_builder.reset.agents".
_NAMES: dict[tuple[str, ...], str] = {
    ("action_parser", "parse_actions", "actions"): "action",
    ("action_parser", "parse_actions"): "engine_action",
    ("transition_engine", "step", "actions"): "engine_action",
    ("transition_engine", "step"): "state",
    ("state_mutator", "apply"): "reset_state",
    ("obs_builder", "build_obs"): "obs",
    ("termination_cond", "is_done"): "terminated",
    ("truncation_cond", "is_done"): "truncated",
    ("reward_fn", "get_rewards"): "reward",
    ("shared_info_provider", "create"): "shared_info",
    ("shared_info_provider", "set_state"): "shared_info",
    ("shared_info_provider", "step"): "shared_info",
}

ALTER_STATE = "alter_state"
"""How ``core.control`` names a change of the world between two steps."""

_NOT_STORED: Any = object()


class Changes:
    """What was changed since the last step was recorded, for ``core.control``."""

    def __init__(self) -> None:
        self.agents: dict[str, dict[str, dict[str, Any]]] = {}
        self.shared: dict[str, dict[str, Any]] = {}

    def __bool__(self) -> bool:
        return bool(self.agents or self.shared)

    def add(self, name: str, agent: str | None, original: Any, final: Any, by: list[str]) -> None:
        """Keep a change. A second change of the same value keeps the first original.

        :param name: what was changed, such as ``obs``.
        :type name: str
        :param agent: the agent it belongs to, if it belongs to one.
        :type agent: str | None
        :param original: a :func:`snapshot` of the value before.
        :type original: Any
        :param final: a :func:`snapshot` of the value after.
        :type final: Any
        :param by: who changed it.
        :type by: list[str]
        """
        changes = self.shared if agent is None else self.agents.setdefault(agent, {})
        previous = changes.get(name, {} if original is _NOT_STORED else {"original": original})
        before: list[str] = previous.get("by", [])
        change = {key: value for key, value in previous.items() if key == "original"}
        if final is not _NOT_STORED:
            change["final"] = final
        changes[name] = {**change, "by": [*before, *(id for id in by if id not in before)]}


def snapshot(value: Any) -> Any:
    """Copy a value so that it can be recorded, whatever happens to it later.

    :param value: the value.
    :type value: Any
    :return: its plain copy, where parts that aren't plain are None. If the value itself isn't
        plain, a mark that tells :class:`Changes` not to store it.
    :rtype: Any
    """
    return _copy_arrays(to_plain(value, lambda part: _NOT_STORED if part is value else None))


def snapshot_state(state: Any, codec: StateCodec[Any, Any] | None) -> Any:
    """Copy a state so that it can be recorded.

    :param state: the state.
    :type state: Any
    :param codec: its codec, if there is one.
    :type codec: StateCodec | None
    :return: its plain copy, or the same mark as :func:`snapshot` if it can't be made.
    :rtype: Any
    """
    if codec is None:
        return _NOT_STORED
    try:
        return codec.dump(state)
    except Exception:  # a wrong state is what the change may be about
        return _NOT_STORED


def _copy_arrays(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _copy_arrays(item) for key, item in cast(dict[str, Any], value).items()}
    if isinstance(value, list):
        return [_copy_arrays(item) for item in cast(list[Any], value)]
    return value.copy() if is_array(value) else value


def _snapshot_original(original: Any, final: Any) -> Any:
    """Copy the value from before, unless it was changed in place: what it was is then lost."""
    if original is final and not isinstance(original, (int, float, str, type(None))):
        return _NOT_STORED
    return snapshot(original)


class ControllerRunner:
    """Calls one controller around each call to a component, and applies what it returns.

    To use several controllers, give it one that is made of them, such as
    :class:`~rlgym_lab.core.controller.ControllerChain`.

    :param controller: the controller, if there is one.
    :type controller: Controller | None
    :param env: the user's env.
    :type env: RLGym
    :param names: the names of its agents.
    :type names: AgentNames
    :param codec: the codec of its state, if there is one.
    :type codec: StateCodec | None
    :param turned_off: called with the id of a controller that failed, and its error.
    :type turned_off: Callable[[str, Exception], None]
    """

    def __init__(
        self,
        controller: Controller | None,
        env: RLGym[Any, Any, Any, Any, Any, Any, Any, Any],
        names: AgentNames,
        codec: StateCodec[Any, Any] | None,
        turned_off: Callable[[str, Exception], None],
    ) -> None:
        self.changes = Changes()
        self._controller = controller
        self._env = env
        self._names = names
        self._codec = codec
        self._turned_off = turned_off
        self._position = (0, 0)
        self._reset_state: Any = None  # replaces the state the env is about to give to the engine

    def begin(self, episode: int, t: int) -> None:
        """Say which step is about to be made. At ``t = 0``, a new episode starts.

        :param episode: the episode's index in the run.
        :type episode: int
        :param t: the step's index in the episode.
        :type t: int
        """
        self._position = (episode, t)
        # What alter_state did since the last step belongs to this one. Anything else comes from a
        # step that failed.
        if self.changes:
            altered = self.changes.shared.get(ALTER_STATE)
            self.changes = Changes()
            if t > 0 and altered is not None:
                self.changes.shared[ALTER_STATE] = altered
        if t == 0:
            self._reset_state = None
            if self._controller is not None:
                try:
                    self._controller.reset()
                except Exception as error:
                    self._turn_off(self._controller, error)

    def take_changes(self) -> Changes:
        """Give what was changed since the last call, and forget it.

        :return: the changes.
        :rtype: Changes
        """
        changes = self.changes
        if changes:
            self.changes = Changes()
        return changes

    def close(self) -> None:
        """Close the controller."""
        controller, self._controller = self._controller, None
        if controller is not None:
            try:
                controller.close()
            except Exception:
                _log.exception("%s failed to close", type(controller).__name__)

    def call(
        self, component: str, method: str, function: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any]
    ) -> Any:
        """Call a method of a component, with the hooks of the controller around it.

        :param component: the component, by its attribute in the env.
        :type component: str
        :param method: the name of the method.
        :type method: str
        :param function: the method.
        :type function: Callable[..., Any]
        :param args: its arguments.
        :type args: tuple[Any, ...]
        :param kwargs: its arguments given by name.
        :type kwargs: dict[str, Any]
        :return: its result, perhaps changed.
        :rtype: Any
        """
        call = (component, method)
        if self._reset_state is not None and call == ("transition_engine", "set_state") and args:
            args, self._reset_state = (self._reset_state, *args[1:]), None
        if self._controller is None:
            return function(*args, **kwargs)
        shown = self._show_arguments(call, args, kwargs)
        overrides = self._before(call, shown)
        if overrides:
            shown = {**shown, **overrides}
            args, kwargs = self._replace_arguments(call, overrides, args, kwargs)
        if call == ("state_mutator", "apply"):
            return self._apply(call, function, args, kwargs, shown, bool(overrides and "state" in overrides))
        result = function(*args, **kwargs)
        by_agent = method in METHODS_BY_AGENT
        original = self._names.by_key(result) if by_agent else result
        final, changed = self._after(call, shown, original)
        if not changed:
            return result
        return self._names.by_id(final) if by_agent else final

    def _apply(
        self,
        call: Call,
        function: Callable[..., Any],
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        shown: dict[str, Any],
        replaced: bool,
    ) -> Any:
        """Call the state mutator. It changes the state it receives, and RLGym ignores what it returns."""
        result = function(*args, **kwargs)
        state = shown["state"]
        before = snapshot_state(state, self._codec)  # the controller may also change it in place
        final, _ = self._after(call, shown, state, before)
        if replaced or final is not state:
            self._reset_state = final
        return result

    def _before(self, call: Call, args: dict[str, Any]) -> dict[str, Any] | None:
        """Call ``before``, and give the whole new value of each argument it changed."""

        def hook(controller: Controller, ctx: HookContext) -> tuple[Any, list[Key]]:
            overrides = controller.before(ctx, _fresh(args))
            return overrides, ctx.check_args(args, overrides)

        ctx = self._context(call, args)
        overrides, keys = self._try(ctx, hook)
        if not keys:
            return None
        merged = ctx.merge_args(args, overrides)
        for name, agent in keys:
            assert name is not None
            self._record(ctx, (name, agent), args[name], merged[name], name in _STATES)
        return {name: merged[name] for name in overrides}

    def _after(self, call: Call, args: dict[str, Any], result: Any, before: Any = None) -> tuple[Any, bool]:
        """Call ``after``, and give the result and whether it changed."""
        by_agent = call[1] in METHODS_BY_AGENT

        def hook(controller: Controller, ctx: HookContext) -> tuple[Any, list[Key]]:
            override = controller.after(ctx, _fresh(args), dict(result) if by_agent else result)
            return override, ctx.check_result(result, override)

        ctx = self._context(call, result)
        override, keys = self._try(ctx, hook)
        final = ctx.merge_result(result, override)
        is_state = call[0] in ("transition_engine", "state_mutator") and call[1] in _RESULT_STATE
        for key in keys:
            self._record(ctx, key, result, final, is_state, before)
        return final, bool(keys)

    def _context(self, call: Call, original: Any) -> HookContext:
        return HookContext(*call, original, *self._position, self._env, self._codec, self._names)

    def _try(
        self, ctx: HookContext, hook: Callable[[Controller, HookContext], tuple[Any, list[Key]]]
    ) -> tuple[Any, list[Key]]:
        """Call the controller, and turn it off if it fails."""
        controller = self._controller
        if controller is None:  # it failed just before
            return None, []
        returned: tuple[Any, list[Key]] = None, []
        try:
            returned = hook(controller, ctx)
        except Exception as error:
            self._turn_off(controller, error)
        for id, error in ctx.failures:  # of the controllers inside it
            self._turned_off(id, error)
        return returned

    def _turn_off(self, controller: Controller, error: Exception) -> None:
        name = type(controller).__name__
        _log.error("the controller %s failed and was turned off", name, exc_info=error)
        self.close()
        self._turned_off(name, error)

    def _record(
        self, ctx: HookContext, key: Key, original: Any, final: Any, is_state: bool, before: Any = None
    ) -> None:
        if ctx.component == "renderer":  # it isn't part of a step
            return
        argument, agent = key
        where = (ctx.component, ctx.method) if argument is None else (ctx.component, ctx.method, argument)
        if agent is not None:
            original, final = original.get(agent), final[agent]
        if is_state:
            if before is None:
                before = _NOT_STORED if original is final else snapshot_state(original, self._codec)
            after = snapshot_state(final, self._codec)
        else:
            before, after = _snapshot_original(original, final), snapshot(final)
        by = [id for credited, id in ctx.credits if credited == key] or [type(self._controller).__name__]
        self.changes.add(_NAMES.get(where, ".".join(where)), agent, before, after, by)

    def _show_arguments(self, call: Call, args: tuple[Any, ...], kwargs: dict[str, Any]) -> dict[str, Any]:
        arguments = {**dict(zip(_ARGUMENTS[call], args, strict=False)), **kwargs}
        for name, value in arguments.items():
            if name in ARGUMENTS_BY_AGENT:
                arguments[name] = self._names.by_key(value)
            elif name == "agents":
                arguments[name] = [self._names.key(agent) for agent in value]
        return arguments

    def _replace_arguments(
        self, call: Call, values: dict[str, Any], args: tuple[Any, ...], kwargs: dict[str, Any]
    ) -> tuple[tuple[Any, ...], dict[str, Any]]:
        positions = {name: position for position, name in enumerate(_ARGUMENTS[call][: len(args)])}
        new_args, new_kwargs = list(args), dict(kwargs)
        for name, value in values.items():
            if name in ARGUMENTS_BY_AGENT:
                value = self._names.by_id(value)
            elif name == "agents":
                value = [self._names.id(key) for key in value]
            if name in positions:
                new_args[positions[name]] = value
            else:
                new_kwargs[name] = value
        return tuple(new_args), new_kwargs


def _fresh(arguments: dict[str, Any]) -> dict[str, Any]:
    """Copy the dicts and lists of the arguments, so that a controller can't change them by mistake."""
    return {
        name: dict(value) if name in ARGUMENTS_BY_AGENT else list(value) if name == "agents" else value
        for name, value in arguments.items()
    }
