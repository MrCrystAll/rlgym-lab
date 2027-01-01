"""The names of the agents in messages. RLGym allows ids that aren't text."""

from collections.abc import Mapping
from typing import Any


class AgentNames:
    """Gives each agent of an env a name that is text, and keeps it for the whole run."""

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
            name = key = str(agent)
            number = 2
            while key in self._ids:  # such as 1 and "1"
                key = f"{name}-{number}"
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
