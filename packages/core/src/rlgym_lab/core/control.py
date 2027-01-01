"""Runs the controllers around each call of an env to its components, and keeps what they changed."""

import logging
from collections.abc import Callable, Mapping
from typing import Any, cast

from rlgym.api import RLGym
from rlgym_lab.core.agent_names import AgentNames
from rlgym_lab.core.codec import StateCodec
from rlgym_lab.core.controller import Controller, HookContext, LoadedController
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

_SHORTCUTS_BEFORE: dict[Call, tuple[str, str]] = {("action_parser", "parse_actions"): ("on_actions", "actions")}
_SHORTCUTS_AFTER: dict[Call, str] = {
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

_HOOKS = {"before", "after", *_SHORTCUTS_AFTER.values(), *(hook for hook, _ in _SHORTCUTS_BEFORE.values())}

_BY_AGENT = {"actions", "is_terminated", "is_truncated"}  # arguments
_RESULT_BY_AGENT = {"build_obs", "parse_actions", "is_done", "get_rewards"}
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


def _has(controller: Controller, hook: str) -> bool:
    return getattr(type(controller), hook) is not getattr(Controller, hook) or hook in vars(controller)


class ControllerChain:
    """The controllers of an env, in the order the user set.

    :param controllers: the controllers, by id.
    :type controllers: Mapping[str, LoadedController]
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
        controllers: Mapping[str, LoadedController],
        env: RLGym[Any, Any, Any, Any, Any, Any, Any, Any],
        names: AgentNames,
        codec: StateCodec[Any, Any] | None,
        turned_off: Callable[[str, Exception], None],
    ) -> None:
        self.changes = Changes()
        self._controllers = dict(controllers)
        self._used = self._find_used()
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
            self._each(lambda controller: controller.reset())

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
        """Close every controller."""
        self._each(lambda controller: controller.close())
        self._controllers.clear()
        self._used.clear()

    def call(
        self, component: str, method: str, function: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any]
    ) -> Any:
        """Call a method of a component, with the hooks of the controllers around it.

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
        if not self._used:
            return function(*args, **kwargs)
        call = (component, method)
        if self._reset_state is not None and call == ("transition_engine", "set_state") and args:
            args, self._reset_state = (self._reset_state, *args[1:]), None
        shortcut, argument = _SHORTCUTS_BEFORE.get(call, ("", ""))
        if self._any("before", shortcut):
            args, kwargs = self._run_before(call, shortcut, argument, args, kwargs)
        shortcut = _SHORTCUTS_AFTER.get(call, "")
        if not self._any("after", shortcut):
            return function(*args, **kwargs)
        arguments = self._show_arguments(call, args, kwargs)
        in_place = call == ("state_mutator", "apply")
        before = None
        result = function(*args, **kwargs)
        if in_place:  # RLGym ignores what it returns: it changes the state it receives
            before, result = result, arguments["state"]
        changed = self._run_after(call, shortcut, arguments, result)
        if not in_place:
            return changed
        if changed is not result:
            self._reset_state = changed
        return before

    def _any(self, *hooks: str) -> bool:
        return any(hook in self._used for hook in hooks)

    def _find_used(self) -> set[str]:
        """The hooks that at least one controller has. Looking for them at every call would be slow."""
        return {hook for item in self._controllers.values() for hook in _HOOKS if _has(item.controller, hook)}

    def _run_before(
        self, call: Call, shortcut: str, argument: str, args: tuple[Any, ...], kwargs: dict[str, Any]
    ) -> tuple[tuple[Any, ...], dict[str, Any]]:
        originals = self._show_arguments(call, args, kwargs)
        # A shortcut changes one argument, so the others are not copied for it.
        names = originals if self._any("before") else (argument,)
        copies = {name: self._copy(name in _STATES, name in _BY_AGENT, originals[name]) for name in names}
        current = dict(originals)
        by: dict[tuple[str, str | None], list[str]] = {}

        def general(item: LoadedController) -> None:
            ctx = self._context(call, originals, item)
            for name, value in (item.controller.before(ctx, _fresh(current)) or {}).items():
                if name not in current:
                    raise ValueError(f"{'.'.join(call)} has no argument {name}")
                change(item, name, value)

        def short(item: LoadedController) -> None:
            ctx = self._context(call, originals[argument], item)
            value = getattr(item.controller, shortcut)(ctx, dict(current[argument]))
            if value is not None:
                change(item, argument, value)

        def change(item: LoadedController, name: str, value: Any) -> None:
            if name in _BY_AGENT:
                self._check_agents(item, value, current[name])
                current[name] = {**current[name], **value}
                changed.extend((name, agent) for agent in value)
            else:
                current[name] = value
                changed.append((name, None))

        for id, item in list(self._controllers.items()):
            changed: list[tuple[str, str | None]] = []
            previous = dict(current)
            for hook, run in (("before", general), (shortcut, short)):
                if hook and _has(item.controller, hook) and not self._try(id, run, item):
                    current, changed = previous, []
                    break
            for key in changed:
                by.setdefault(key, []).append(id)

        for (name, agent), ids in by.items():
            self._record((*call, name), name in _STATES, agent, copies[name], current[name], ids)
        positions = {name: position for position, name in enumerate(_ARGUMENTS[call][: len(args)])}
        new_args, new_kwargs = list(args), dict(kwargs)
        for name in {name for name, _ in by}:
            value = current[name]
            if name in _BY_AGENT:
                value = self._names.by_id(value)
            elif name == "agents":
                value = [self._names.id(key) for key in value]
            if name in positions:
                new_args[positions[name]] = value
            else:
                new_kwargs[name] = value
        return tuple(new_args), new_kwargs

    def _run_after(self, call: Call, shortcut: str, arguments: dict[str, Any], result: Any) -> Any:
        by_agent = call[1] in _RESULT_BY_AGENT
        is_state = call[0] in ("transition_engine", "state_mutator") and call[1] in _RESULT_STATE
        original = current = self._names.by_key(result) if by_agent else result
        copy = self._copy(is_state, by_agent, original)
        by: dict[str | None, list[str]] = {}

        def general(item: LoadedController) -> None:
            shown = dict(current) if by_agent else current
            change(item, item.controller.after(self._context(call, original, item), _fresh(arguments), shown))

        def short(item: LoadedController) -> None:
            shown = dict(current) if by_agent else current
            change(item, getattr(item.controller, shortcut)(self._context(call, original, item), shown))

        def change(item: LoadedController, value: Any) -> None:
            nonlocal current
            if value is None:
                return
            if original is None:
                raise ValueError(f"{'.'.join(call)} returns nothing, so there is nothing to change")
            if by_agent:
                self._check_agents(item, value, current)
                current = {**current, **value}
                changed.extend(value)
            else:
                current = value
                changed.append(None)

        for id, item in list(self._controllers.items()):
            changed: list[str | None] = []
            previous = current
            for hook, run in (("after", general), (shortcut, short)):
                if hook and _has(item.controller, hook) and not self._try(id, run, item):
                    current, changed = previous, []
                    break
            for agent in changed:
                by.setdefault(agent, []).append(id)

        if not by:
            return result
        for agent, ids in by.items():
            self._record(call, is_state, agent, copy, current, ids)
        return self._names.by_id(current) if by_agent else current

    def _show_arguments(self, call: Call, args: tuple[Any, ...], kwargs: dict[str, Any]) -> dict[str, Any]:
        arguments = {**dict(zip(_ARGUMENTS[call], args, strict=False)), **kwargs}
        for name, value in arguments.items():
            if name in _BY_AGENT:
                arguments[name] = self._names.by_key(value)
            elif name == "agents":
                arguments[name] = [self._names.key(agent) for agent in value]
        return arguments

    def _copy(self, is_state: bool, by_agent: bool, value: Any) -> Any:
        """Copy a value before the controllers see it, because one may change it in place."""
        if is_state:
            return snapshot_state(value, self._codec)
        return {agent: snapshot(item) for agent, item in value.items()} if by_agent else snapshot(value)

    def _record(
        self, where: tuple[str, ...], is_state: bool, agent: str | None, copy: Any, current: Any, ids: list[str]
    ) -> None:
        if where[0] == "renderer":  # it isn't part of a step
            return
        name = _NAMES.get(where, ".".join(where))
        if agent is not None:
            self.changes.add(name, agent, copy.get(agent), snapshot(current[agent]), ids)
        else:
            self.changes.add(name, None, copy, self._copy(is_state, False, current), ids)

    def _context(self, call: Call, original: Any, item: LoadedController) -> HookContext:
        episode, t = self._position
        return HookContext(*call, original, self._allowed(item), episode, t, self._codec, self._env)

    def _allowed(self, item: LoadedController) -> list[str]:
        try:
            agents = [self._names.key(agent) for agent in self._env.agents]
        except Exception:  # some engines don't know them before the first state
            return []
        return [agent for agent in agents if item.agents is None or agent in item.agents]

    def _check_agents(self, item: LoadedController, overrides: Any, current: dict[str, Any]) -> None:
        if not isinstance(overrides, Mapping):
            raise TypeError(f"a hook returns a dict with the agents to change, not {type(overrides).__name__}")
        known = {*current, *self._allowed(LoadedController(item.controller))}
        for agent in cast(Mapping[Any, Any], overrides):
            if agent not in known:
                raise ValueError(f"there is no agent {agent}")
            if item.agents is not None and agent not in item.agents:
                raise ValueError(f"it changed the agent {agent}, which it wasn't given")

    def _each(self, function: Callable[[Controller], None]) -> None:
        for id, item in list(self._controllers.items()):
            self._try(id, lambda item: function(item.controller), item)

    def _try(self, id: str, function: Callable[[LoadedController], None], item: LoadedController) -> bool:
        """Call a controller, and turn it off if it fails."""
        try:
            function(item)
            return True
        except Exception as error:
            _log.exception("the controller %s failed and was turned off", id)
            del self._controllers[id]
            self._used = self._find_used()
            try:
                item.controller.close()
            except Exception:
                _log.exception("%s failed to close", id)
            self._turned_off(id, error)
            return False


def _fresh(arguments: dict[str, Any]) -> dict[str, Any]:
    """Copy the dicts and lists of the arguments, so that a controller can't change them by mistake."""
    return {
        name: dict(value) if name in _BY_AGENT else list(value) if name == "agents" else value
        for name, value in arguments.items()
    }
