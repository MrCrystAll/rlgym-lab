"""Keeps the format of each channel of an env, for the ``channels`` event."""

import logging
from collections.abc import Mapping
from typing import Any, cast, get_args, get_origin

from rlgym_lab.core.codec import StateCodec
from rlgym_lab.core.formats import (
    STATE,
    UNKNOWN,
    Format,
    annotation,
    common_format,
    fill_unknown,
    format_of,
    format_of_type,
    is_known,
    merge_formats,
)
from rlgym_lab.core.observer import Collected, Observer

_log = logging.getLogger(__name__)


class ChannelFormats:
    """The format of each channel, from the return type of its observer's ``collect``, then its values.

    An observer's types are trusted. The env's types are compared with the values, which win.

    :param codec: the codec of the env's state, if there is one.
    :type codec: StateCodec | None
    :param env_types: what the env declares, from :func:`~rlgym_lab.core.env_types.read_env_types`.
    :type env_types: Mapping[str, Format] | None
    """

    def __init__(
        self, codec: StateCodec[Any, Any] | None = None, env_types: Mapping[str, Format] | None = None
    ) -> None:
        self._state: dict[str, Format] = {} if codec is None else {STATE: f"codec:{codec.id}@{codec.version}"}
        self._env_types = dict(env_types or {})
        self._formats: dict[str, dict[str, Format]] = {}
        self._announced: dict[str, dict[str, Format]] = {}
        self._declared: dict[str, dict[str, Format]] = {}  # from the observers' types only
        self._from_env: dict[str, dict[str, Format]] = {}  # completed with the env's types
        self._changed_type: set[str] = set()  # channels already warned about

    def update(self, channel: str, observer: Observer, values: dict[str, dict[str, Any]]) -> None:
        """Complete the format of a channel with the values of a step, and warn if their type changed.

        :param channel: the channel.
        :type channel: str
        :param observer: its observer.
        :type observer: Observer
        :param values: its plain values, under ``agents`` and ``global``.
        :type values: dict[str, dict[str, Any]]
        """
        if channel not in self._declared:
            self._declared[channel], expected = self._read_types(channel, observer)
            self._formats[channel] = self._from_env[channel] = expected
        declared, known = self._declared[channel], self._formats[channel]
        new: dict[str, Format] = {}
        for part, content in values.items():
            if part in declared and is_known(declared[part]):
                continue
            found = common_format(map(format_of, content.values())) if part == "agents" else format_of(content)
            new[part] = fill_unknown(declared.get(part, UNKNOWN), found)
        if not new:
            return
        merged = merge_formats(cast(Format, known), cast(Format, new))
        if merged is not None:
            self._formats[channel] = cast(dict[str, Format], merged)
            return
        expected = self._from_env.pop(channel, None)
        if expected is not None and merge_formats(cast(Format, expected), cast(Format, new)) is None:
            self._formats[channel] = {**known, **new}
            _log.warning("%s: the types of the env say %s, but its values are %s", channel, expected, new)
        elif channel not in self._changed_type:
            self._changed_type.add(channel)
            _log.warning("%s changed type: it was announced as %s, and is now %s", channel, known, new)

    def remove(self, channel: str) -> None:
        """Forget a channel that was turned off. This alone is not a change to announce.

        :param channel: the channel.
        :type channel: str
        """
        self._formats.pop(channel, None)
        self._announced.pop(channel, None)

    def to_announce(self) -> dict[str, dict[str, Format]] | None:
        """Give the formats if they changed since the last call.

        :return: the format of every channel, or None if there is nothing new.
        :rtype: dict[str, dict[str, Format]] | None
        """
        if self._formats == self._announced:
            return None
        self._announced = dict(self._formats)
        return dict(self._formats)

    def _read_types(self, channel: str, observer: Observer) -> tuple[dict[str, Format], dict[str, Format]]:
        """Read the format of each used part from the return type of ``collect``.

        The first ones leave unknown what depends on the env, and the second ones use its types.
        """
        try:
            kind = annotation(observer.collect, "return")
            options = (kind, *get_args(kind))  # it may be "Collected[…] | None"
            types = next((get_args(option) for option in options if get_origin(option) is Collected), ())
            parts = dict(zip(("agents", "global"), types, strict=False))
            declared = {part: format_of_type(item, self._state) for part, item in parts.items()}
            expected = {part: format_of_type(item, {**self._state, **self._env_types}) for part, item in parts.items()}
        except Exception as error:
            _log.warning("%s: the types of collect can't be read, so its values are used: %s", channel, error)
            return {}, {}
        return (
            {part: item for part, item in declared.items() if item != "null"},
            {part: fill_unknown(item, "null") for part, item in expected.items() if item not in ("null", UNKNOWN)},
        )
