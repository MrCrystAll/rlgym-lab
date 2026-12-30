"""Capability names, such as ``env.multi_agent`` or ``ui.state-setter/editor@1``."""

import re
from dataclasses import dataclass

GROUPS = ("env", "mode", "channel", "input", "policy", "topic", "ui")

# Groups whose capabilities come from another plugin, named "<plugin id>/<name>".
PLUGIN_GROUPS = ("topic", "ui")

_WORD = r"[A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)*"
_CAPABILITY = re.compile(rf"(?P<group>[a-z]+)\.(?P<name>\*|{_WORD}(?:/{_WORD})?)(?:@(?P<version>\d+))?")
_OFFER = re.compile(rf"{_WORD}(?:@\d+)?")


@dataclass(frozen=True)
class Capability:
    """A capability a module needs or offers.

    :param group: who provides it: one of :data:`GROUPS`.
    :param name: its name in the group; ``*`` stands for any.
    :param version: its version, or None when it doesn't matter.
    """

    group: str
    name: str
    version: int | None = None

    @classmethod
    def parse(cls, text: str) -> "Capability":
        """Read a capability name.

        :param text: the name, as written in a manifest.
        :type text: str
        :return: the capability.
        :rtype: Capability
        :raises ValueError: if the text is not a valid name.
        """
        match = _CAPABILITY.fullmatch(text)
        if match is None:
            raise ValueError(f'"{text}" is not a capability name, such as "env.renderer"')
        group, name, version = match["group"], match["name"], match["version"]
        if group not in GROUPS:
            raise ValueError(f'"{text}" must start with one of: {", ".join(GROUPS)}')
        if (group in PLUGIN_GROUPS) != ("/" in name):
            if group in PLUGIN_GROUPS:
                raise ValueError(f'"{text}" must name the plugin: "{group}.<plugin id>/<name>"')
            raise ValueError(f'"{text}" can\'t contain "/"')
        return cls(group, name, int(version) if version else None)

    @property
    def provider(self) -> str | None:
        """The id of the plugin that provides it, or None outside :data:`PLUGIN_GROUPS`."""
        return self.name.split("/")[0] if self.group in PLUGIN_GROUPS else None

    def accepts(self, offered: "Capability") -> bool:
        """Whether something offered meets this need. Without a version, any version does.

        :param offered: a capability that is available.
        :type offered: Capability
        :return: True if it meets the need.
        :rtype: bool
        """
        return (
            self.group == offered.group and self.name in ("*", offered.name) and self.version in (None, offered.version)
        )

    def __str__(self) -> str:
        return f"{self.group}.{self.name}" + ("" if self.version is None else f"@{self.version}")


def check_capability(text: str) -> str:
    """Check a capability name and return it unchanged.

    :param text: the name.
    :type text: str
    :return: the same name.
    :rtype: str
    :raises ValueError: if it is not valid.
    """
    Capability.parse(text)
    return text


def check_offer(text: str) -> str:
    """Check the name of a topic or UI piece a module offers, such as ``editor@1``.

    :param text: the name, without the group and the plugin id.
    :type text: str
    :return: the same name.
    :rtype: str
    :raises ValueError: if it is not valid.
    """
    if _OFFER.fullmatch(text) is None:
        raise ValueError(f'"{text}" is not a valid name, such as "editor@1"')
    return text
