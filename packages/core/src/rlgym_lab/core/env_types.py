"""Reads what an env declares about its obs, actions and rewards, in the types of its components."""

import inspect
from collections.abc import Callable
from typing import Any, cast, get_args, get_origin

from rlgym.api import ActionParser, ObsBuilder, RewardFunction, RLGym
from rlgym.api.typing import ActionType, EngineActionType, ObsType, RewardType
from rlgym_lab.core.formats import ACTION, ENGINE_ACTION, OBS, REWARD, UNKNOWN, Format, annotation, format_of_type


def read_env_types(env: RLGym[Any, Any, Any, Any, Any, Any, Any, Any]) -> dict[str, Format]:
    """Find the formats of an env's obs, actions, engine actions and rewards, from its types.

    The types come from the methods of its components, such as ``-> dict[str, float]``, or else from
    their class, such as ``RewardFunction[str, MyState, float]``.

    :param env: the env. Its components must not be wrapped yet.
    :type env: RLGym
    :return: the format of each, without those that the types don't tell.
    :rtype: dict[str, Format]
    """
    found = {
        OBS: _format(env.obs_builder.build_obs, "return", ObsBuilder, ObsType),
        ACTION: _format(env.action_parser.parse_actions, None, ActionParser, ActionType),
        ENGINE_ACTION: _format(env.action_parser.parse_actions, "return", ActionParser, EngineActionType),
        REWARD: _format(env.reward_fn.get_rewards, "return", RewardFunction, RewardType),
    }
    return {name: declared for name, declared in found.items() if declared != UNKNOWN}


def _format(method: Callable[..., Any], name: str | None, base: type[Any], variable: Any) -> Format:
    """The format of one agent's value, from the method's type (its first argument if ``name`` is None)."""

    def from_method() -> Any:
        by_agent = annotation(method, name or next(iter(inspect.signature(method).parameters)))
        return get_args(by_agent)[1] if get_origin(by_agent) is dict else Any

    def from_class() -> Any:
        owner = cast(type[Any], type(getattr(method, "__self__", None)))
        arguments = base_arguments(owner, base)
        return arguments[cast(Any, base).__parameters__.index(variable)] if arguments else Any

    for read in (from_method, from_class):
        try:
            declared = format_of_type(read())
        except Exception:  # a name only type checkers have, or a custom type: the values will tell
            continue
        if declared != UNKNOWN:
            return declared
    return UNKNOWN


def base_arguments(kind: Any, base: type[Any]) -> tuple[Any, ...]:
    """Find what a class gives as the type arguments of a generic class it inherits, even indirectly.

    :param kind: the class.
    :type kind: Any
    :param base: the generic class.
    :type base: type[Any]
    :return: the arguments, or nothing if it doesn't give any.
    :rtype: tuple[Any, ...]
    """
    parents = cast(dict[str, Any], vars(kind)).get("__orig_bases__", kind.__bases__)
    for parent in parents:
        origin, arguments = get_origin(parent) or parent, get_args(parent)
        if origin is base:
            return arguments
        if isinstance(origin, type) and issubclass(origin, base):
            given = dict(zip(getattr(origin, "__parameters__", ()), arguments, strict=False))
            return tuple(given.get(argument, argument) for argument in base_arguments(origin, base))
    return ()
