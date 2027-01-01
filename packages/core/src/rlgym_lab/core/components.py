"""Puts the lab between an ``RLGym`` and its components, without changing them."""

from collections.abc import Callable
from typing import Any

from rlgym.api import RLGym

# The components of an RLGym, by attribute, and their methods that go through the lab.
COMPONENTS: dict[str, tuple[str, ...]] = {
    "state_mutator": ("apply",),
    "obs_builder": ("reset", "build_obs"),
    "action_parser": ("reset", "parse_actions"),
    "transition_engine": ("step", "set_state", "create_base_state"),
    "termination_cond": ("reset", "is_done"),
    "truncation_cond": ("reset", "is_done"),
    "reward_fn": ("reset", "get_rewards"),
    "shared_info_provider": ("create", "set_state", "step"),
    "renderer": ("render",),
}

Intercept = Callable[[str, str, Callable[..., Any], tuple[Any, ...], dict[str, Any]], Any]
"""Receives the component's attribute, the method's name, the method and its arguments, and returns its result."""


class _Wrapped:
    """Stands for a component. Everything except the listed methods goes straight to it.

    The component itself is left alone, so what it calls on itself doesn't go through the lab, and
    one object can be used as two components.
    """

    def __init__(self, attribute: str, component: Any, intercept: Intercept) -> None:
        methods = {name: self._method(attribute, component, name, intercept) for name in COMPONENTS[attribute]}
        object.__setattr__(self, "_lab_component", component)
        object.__setattr__(self, "_lab_methods", methods)

    @staticmethod
    def _method(attribute: str, component: Any, name: str, intercept: Intercept) -> Callable[..., Any]:
        def call(*args: Any, **kwargs: Any) -> Any:
            return intercept(attribute, name, getattr(component, name), args, kwargs)

        return call

    def __getattr__(self, name: str) -> Any:
        methods = object.__getattribute__(self, "_lab_methods")
        return methods[name] if name in methods else getattr(object.__getattribute__(self, "_lab_component"), name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(object.__getattribute__(self, "_lab_component"), name, value)

    def _component_class(self) -> Any:
        component: Any = object.__getattribute__(self, "_lab_component")
        return component.__class__

    __class__ = property(_component_class)  # so isinstance still works  # pyright: ignore


def wrap_components(env: RLGym[Any, Any, Any, Any, Any, Any, Any, Any], intercept: Intercept) -> None:
    """Make every call an env makes to its components go through a function.

    :param env: the env. Its components are replaced by stand-ins.
    :type env: RLGym
    :param intercept: called in place of the component's method.
    :type intercept: Intercept
    """
    for attribute in COMPONENTS:
        component = getattr(env, attribute)
        if component is not None:
            setattr(env, attribute, _Wrapped(attribute, component, intercept))
