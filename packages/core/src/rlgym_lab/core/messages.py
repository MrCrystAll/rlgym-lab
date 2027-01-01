"""Messages between an env process and the server (``docs/specs/protocol.md``).

A message is two msgpack frames: the envelope, then the payload. The payload can be written to a
recording as it is, without decoding it.
"""

import time
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cached_property
from typing import Any, cast

import msgpack
from rlgym_lab.core.plain import describe_type, is_array

PROTOCOL_VERSION = 0

_msgpack = cast(Any, msgpack)  # it has no types
_ARRAY = {"nd", "shape", "data"}


class ProtocolError(Exception):
    """A message that can't be read, or that comes from another version of the protocol."""


def _pack_other(value: Any) -> Any:
    if not is_array(value) or value.dtype.kind not in "biuf":
        raise TypeError(f"{describe_type(value)} can't be sent")
    little_endian = value.astype(value.dtype.newbyteorder("<"), copy=False)
    return {"nd": value.dtype.name, "shape": list(value.shape), "data": little_endian.tobytes()}


def _unpack_dict(value: dict[str, Any]) -> Any:
    # Plain values never hold bytes, so a dict of the user can't be taken for an array.
    if value.keys() != _ARRAY or not isinstance(value["data"], bytes):
        return value
    import numpy as np  # the core doesn't need it, but whoever sends arrays has it

    dtype = cast(Any, np.dtype(value["nd"])).newbyteorder("<")
    array: Any = np.frombuffer(value["data"], dtype)
    return array.reshape(value["shape"])


def pack(value: Any) -> bytes:
    """Encode plain values. An array becomes its type, its shape and its bytes.

    :param value: what :func:`~rlgym_lab.core.plain.to_plain` returned.
    :type value: Any
    :return: the msgpack data.
    :rtype: bytes
    :raises TypeError: for a value that isn't plain.
    """
    # Python allows text that UTF-8 can't write. A "?" there is better than an env that stops.
    return _msgpack.packb(value, default=_pack_other, unicode_errors="replace")


def unpack(data: bytes) -> Any:
    """Decode what :func:`pack` returned.

    :param data: the msgpack data.
    :type data: bytes
    :return: the values. Arrays can't be written to: copy them first.
    :rtype: Any
    :raises ProtocolError: if the data is damaged.
    """
    try:
        return _msgpack.unpackb(data, object_hook=_unpack_dict)
    except (ValueError, TypeError, _msgpack.UnpackException) as error:
        raise ProtocolError(f"a message can't be read: {error}") from error


@dataclass(frozen=True)
class Message:
    """A message that was received.

    :param kind: what it is, such as ``step`` or ``set_state``.
    :type kind: str
    :param session: the session's id.
    :type session: str
    :param env: the number of the env in the session.
    :type env: int
    :param seq: its number, counted from 0 by the sender. Each direction has its own count.
    :type seq: int
    :param time: when it was sent, in seconds since 1970.
    :type time: float
    :param data: the payload, still encoded.
    :type data: bytes
    """

    kind: str
    session: str
    env: int
    seq: int
    time: float
    data: bytes

    @cached_property
    def payload(self) -> dict[str, Any]:
        """The payload, decoded the first time it is read."""
        return unpack(self.data)

    @classmethod
    def read(cls, frames: Sequence[bytes]) -> "Message":
        """Read the two frames of a message.

        :param frames: the envelope and the payload.
        :type frames: Sequence[bytes]
        :return: the message.
        :rtype: Message
        :raises ProtocolError: if it can't be read, or has another version of the protocol.
        """
        envelope = unpack(frames[0]) if len(frames) == 2 else None
        if not isinstance(envelope, dict) or "v" not in envelope:
            raise ProtocolError("this isn't a message of rlgym-lab")
        fields = cast(dict[str, Any], envelope)
        if fields["v"] != PROTOCOL_VERSION:
            raise ProtocolError(
                f"the other side uses version {fields['v']} of the protocol, this one uses {PROTOCOL_VERSION}: "
                "install the same version of rlgym-lab on both"
            )
        try:
            return cls(**{name: fields[name] for name in ("kind", "session", "env", "seq", "time")}, data=frames[1])
        except KeyError as error:
            raise ProtocolError(f"a message has no {error}") from error


class MessageWriter:
    """Builds the messages of one sender, and counts them.

    :param session: the session's id.
    :type session: str
    :param env: the number of the env in the session.
    :type env: int
    """

    def __init__(self, session: str, env: int) -> None:
        self.session = session
        self.env = env
        self._seq = 0

    def write(self, kind: str, payload: dict[str, Any]) -> tuple[int, list[bytes]]:
        """Encode a message.

        :param kind: what it is.
        :type kind: str
        :param payload: plain values.
        :type payload: dict[str, Any]
        :return: its number and its two frames.
        :rtype: tuple[int, list[bytes]]
        :raises TypeError: if the payload holds a value that isn't plain. The number isn't used up.
        """
        data = pack(payload)
        seq = self._seq
        envelope = {
            "v": PROTOCOL_VERSION,
            "kind": kind,
            "session": self.session,
            "env": self.env,
            "seq": seq,
            "time": time.time(),
        }
        self._seq += 1
        return seq, [pack(envelope), data]
