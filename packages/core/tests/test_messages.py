import math
from typing import Any

import msgpack  # pyright: ignore[reportMissingTypeStubs]
import numpy as np
import pytest
from rlgym_lab.core.messages import Message, MessageWriter, ProtocolError, pack, unpack


@pytest.mark.parametrize(
    "value",
    [
        None,
        {"a": [1, 2.5, True, "é", None], "b": {}},
        {"biggest": 2**64 - 1, "smallest": -(2**63)},
        [math.inf, -math.inf],
        {"nd": "a", "shape": "b", "data": "c"},  # looks like an array, but a user can name things this way
    ],
)
def test_plain_values_come_back(value: Any) -> None:
    assert unpack(pack(value)) == value


@pytest.mark.parametrize(
    "array",
    [
        np.arange(6, dtype=np.float32).reshape(2, 3),
        np.arange(12).reshape(3, 4)[:, ::2],  # not contiguous in memory
        np.arange(6, dtype=np.float64).reshape(2, 3).T,
        np.array([True, False]),
        np.array(3, np.int8),
        np.zeros((0, 4), np.uint16),
        np.array([1.5, math.inf], np.float16),
        np.array([1, 2], ">i4"),
    ],
)
def test_arrays_come_back(array: Any) -> None:
    (again,) = unpack(pack([array]))
    assert again.dtype == array.dtype.newbyteorder("=")
    assert again.shape == array.shape
    assert (again == array).all()


def test_format_of_an_array() -> None:
    raw: Any = msgpack.unpackb(pack(np.array([[1, 2]], np.int16)))  # pyright: ignore
    assert raw == {"nd": "int16", "shape": [1, 2], "data": b"\x01\x00\x02\x00"}


@pytest.mark.parametrize("value", [object(), {1}, np.array(["a"]), np.array([None])])
def test_other_values_are_refused(value: Any) -> None:
    with pytest.raises(TypeError, match="can't be sent"):
        pack({"a": [value]})


def test_text_that_utf8_can_not_write() -> None:
    assert unpack(pack("a\ud800b")) == "a?b"


def test_messages_are_numbered() -> None:
    writer = MessageWriter("s-1", 2)
    with pytest.raises(TypeError):
        writer.write("step", {"a": object()})
    first, second = (Message.read(writer.write("step", {"t": t})[1]) for t in range(2))
    assert (first.seq, second.seq) == (0, 1)
    assert (first.kind, first.session, first.env, first.payload) == ("step", "s-1", 2, {"t": 0})
    assert first.time <= second.time


def test_payload_is_its_own_frame() -> None:
    _, frames = MessageWriter("s", 0).write("step", {"t": 1})
    assert Message.read(frames).data == frames[1] == pack({"t": 1})


def envelope(**changes: Any) -> bytes:
    fields = {"v": 0, "kind": "step", "session": "s", "env": 0, "seq": 0, "time": 0.0}
    return pack({**fields, **changes})


@pytest.mark.parametrize(
    ("frames", "expected"),
    [
        ([envelope(v=1), b""], "the other side uses version 1 of the protocol, this one uses 0"),
        ([envelope()], "isn't a message"),
        ([pack([1]), b""], "isn't a message"),
        ([pack({"v": 0}), b""], "has no 'kind'"),
        ([b"\xc1", b""], "can't be read"),
        ([b"", b""], "can't be read"),
    ],
)
def test_bad_messages(frames: list[bytes], expected: str) -> None:
    with pytest.raises(ProtocolError, match=expected):
        Message.read(frames)


@pytest.mark.parametrize("data", [b"\xa5ab", pack({"nd": "float32", "shape": [3], "data": b"1234"})[:-1]])
def test_damaged_payload(data: bytes) -> None:
    message = Message.read([envelope(), data])
    with pytest.raises(ProtocolError, match="can't be read"):
        _ = message.payload


def test_array_with_the_wrong_size() -> None:
    with pytest.raises(ProtocolError, match="can't be read"):
        unpack(pack({"nd": "float32", "shape": [3], "data": b"1234"}))
