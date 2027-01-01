"""What an env process says about its env when it connects: the ``hello`` event."""

import logging
from collections.abc import Callable
from importlib.metadata import PackageNotFoundError, version
from typing import Any

from rlgym_lab.core.codec import StateCodec
from rlgym_lab.core.lab_env import LabEnv
from rlgym_lab.core.plain import NotPlainError, to_plain

_log = logging.getLogger(__name__)


def describe_env(
    env: LabEnv[Any, Any, Any, Any, Any, Any, Any, Any],
    codec: StateCodec[Any, Any] | None = None,
    adapter: str | None = None,
) -> dict[str, Any]:
    """Build the payload of ``hello``.

    Many engines only know their agents once the env was reset, so reset it before.

    :param env: the env.
    :type env: LabEnv
    :param codec: the codec of its state, if there is one.
    :type codec: StateCodec | None
    :param adapter: the name of the package the codec comes from, if it is an installed adapter.
    :type adapter: str | None
    :return: the versions, the agents, their spaces, and the ``env.*`` capabilities.
    :rtype: dict[str, Any]
    """
    agents = env.agent_keys
    capabilities: list[str] = []
    if env.transition_engine.max_num_agents > 1:
        capabilities.append("env.multi_agent")
    if codec is not None:
        capabilities.append(f"env.state_codec@{codec.version}")
    if env.renderer is not None:
        capabilities.append("env.renderer")
    return {
        "rlgym_lab": version("rlgym-lab"),
        "rlgym": _rlgym_version(),
        "adapter": None if adapter is None else {"name": adapter, "version": version(adapter)},
        "state_codec": None if codec is None else f"{codec.id}@{codec.version}",
        "agents": list(agents.values()),
        "spaces": {
            "obs": _spaces("observation", env.observation_space, agents),
            "action": _spaces("action", env.action_space, agents),
        },
        "capabilities": capabilities,
        "converters": [],
    }


def _rlgym_version() -> str:
    try:
        return version("rlgym")
    except PackageNotFoundError:  # only its API is installed
        return version("rlgym-api")


def _spaces(kind: str, space_of: Callable[[Any], Any], agents: dict[Any, str]) -> dict[str, Any]:
    spaces: dict[str, Any] = {}
    problem = None
    for agent, key in agents.items():
        try:
            spaces[key] = to_plain(space_of(agent))
        except NotPlainError as error:
            spaces[key], problem = None, str(error)
        except Exception as error:  # the user's code: a space is only information, so go on without it
            spaces[key], problem = None, f"{type(error).__name__}: {error}"
    if problem is not None:
        _log.warning("the %s space can't be recorded, null is stored: %s", kind, problem)
    return spaces
