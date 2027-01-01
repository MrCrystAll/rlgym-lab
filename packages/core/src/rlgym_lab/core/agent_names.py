"""The names of the agents in messages. For RLGym, an id can be any hashable object."""

import re
from collections.abc import Mapping
from typing import Any

# Python's text for an object without its own, alone or inside another: "<my_bot.Car object at 0x7f3a…>".
# It is different at every run.
_ADDRESS = re.compile(r" at 0x[0-9a-fA-F]+")


class AgentNames:
    """Gives each agent of an env a name that is text, and keeps it for the whole run.

    The name is the id's own text, such as ``blue-0``. An id without a usable one gets a number:
    ``agent-0``, ``agent-1``, in the order the agents are first seen. So the names are the same at
    each run if the env always lists its agents in the same order.

    Like RLGym, it recognizes an agent by ``==`` and ``hash``. If an env makes new ids at each reset
    that aren't equal to the previous ones, they are new agents, with new names.
    """

    def __init__(self) -> None:
        self._keys: dict[Any, str] = {}
        self._ids: dict[str, Any] = {}

    def key(self, agent: Any) -> str:
        """The name of an agent.

        :param agent: its id in the env.
        :type agent: Any
        :return: its name.
        :rtype: str
        """
        if agent not in self._keys:
            name = _text(agent)
            key, number = (name, 2) if name else ("agent-0", 1)
            while key in self._ids:  # such as 1 and "1"
                key = f"{name or 'agent'}-{number}"
                number += 1
            self._keys[agent] = key
            self._ids[key] = agent
        return self._keys[agent]

    def id(self, key: str) -> Any:
        """The id of an agent in the env.

        :param key: its name.
        :type key: str
        :return: its id.
        :rtype: Any
        :raises KeyError: if no agent had this name.
        """
        return self._ids[key]

    def by_key(self, values: Mapping[Any, Any]) -> dict[str, Any]:
        """Name the agents of a dict.

        :param values: a value for each id.
        :type values: Mapping[Any, Any]
        :return: the same values, by name.
        :rtype: dict[str, Any]
        """
        return {self.key(agent): value for agent, value in values.items()}

    def by_id(self, values: Mapping[str, Any]) -> dict[Any, Any]:
        """Undo :meth:`by_key`.

        :param values: a value for each name.
        :type values: Mapping[str, Any]
        :return: the same values, by id.
        :rtype: dict[Any, Any]
        """
        return {self._ids[key]: value for key, value in values.items()}


def _text(agent: Any) -> str | None:
    """The text of an id, or None if it has none that can be used as a name."""
    try:
        text = str(agent)
    except Exception:  # it is the user's code
        return None
    return None if not text.strip() or _ADDRESS.search(text) else text
