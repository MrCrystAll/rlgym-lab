import gc
import logging
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import Any

import numpy as np
import pytest
import zmq
from rlgym_lab.core.connection import CommandError, EnvConnection, ServerConnection
from rlgym_lab.core.messages import Message

WAIT = 10  # seconds. Only reached when something is broken


@pytest.fixture
def server() -> Iterator[ServerConnection]:
    with ServerConnection("s-1") as server:
        yield server


@pytest.fixture
def pool() -> Iterator[ThreadPoolExecutor]:
    with ThreadPoolExecutor() as pool:
        yield pool


def read_all(server: ServerConnection) -> list[Message]:
    """Read the events until the env says bye."""
    events: list[Message] = []
    while not events or events[-1].kind != "bye":
        event = server.receive(WAIT)
        assert event is not None
        events.append(event)
    return events


def next_command(env: EnvConnection) -> Message:
    command = env.receive(WAIT)
    assert command is not None
    return command


def test_events_arrive_in_order(server: ServerConnection) -> None:
    with EnvConnection(server.address, "s-1", env=3) as env:
        obs = np.zeros(2, np.float32)
        for t in range(5):
            obs[:] = t  # envs reuse their arrays
            env.send("step", {"t": t, "obs": obs})
    *steps, bye = read_all(server)
    assert [step.payload["t"] for step in steps] == [0, 1, 2, 3, 4]
    assert [step.payload["obs"].tolist() for step in steps] == [[t, t] for t in range(5)]
    assert {(step.session, step.env) for step in steps} == {("s-1", 3)}
    assert (bye.kind, bye.seq) == ("bye", 5)
    assert server.lost == 0
    assert server.receive(0) is None


def test_env_waits_for_a_slow_server(server: ServerConnection) -> None:
    # Far more than the sockets hold, and nothing is read until the env is stuck.
    count, sent = 300, 0
    data = np.zeros(100_000, np.uint8)
    stuck = threading.Event()

    def run() -> None:
        nonlocal sent
        with EnvConnection(server.address, "s-1") as env:
            for t in range(count):
                env.send("step", {"t": t, "obs": data})
                sent += 1

    thread = threading.Thread(target=run)
    thread.start()
    before = -1
    while sent != before or sent == 0:
        before = sent
        stuck.wait(0.3)
    assert sent < count
    steps = read_all(server)[:-1]
    thread.join()
    assert [step.payload["t"] for step in steps] == list(range(count))
    assert server.lost == 0


def test_lost_events_are_counted(server: ServerConnection, caplog: pytest.LogCaptureFixture) -> None:
    with EnvConnection(server.address, "s-1") as env:
        env.send("step", {})
        env._events_out.write("step", {})  # pyright: ignore[reportPrivateUsage]  # never sent
    read_all(server)
    assert server.lost == 1
    assert [record.message for record in caplog.records] == ["env 0: 1 events are missing before bye 2"]


@pytest.mark.parametrize("socket", ["events", "commands"])
def test_wrong_password_is_refused(server: ServerConnection, socket: str) -> None:
    # The other socket has the right address and password, so each one is checked on its own.
    wrong = replace(server.address, password="wrong")
    with pytest.raises(PermissionError, match="refused the password"):
        EnvConnection(wrong, "s-1")
    kind, address = (zmq.PUSH, wrong.events) if socket == "events" else (zmq.DEALER, wrong.commands)
    context: Any = zmq.Context()
    context.linger = 0
    for password in (b"wrong", b"x", None):
        client = context.socket(kind)
        client.immediate = 1  # only queue messages for a server that accepted the connection
        client.sndtimeo = 300
        if password is not None:
            client.plain_username, client.plain_password = b"rlgym-lab", password
        client.connect(address)
        with pytest.raises(zmq.Again):
            client.send_multipart([b"", b""])
        client.close()
    context.term()
    assert server.receive(0) is None


def test_each_session_has_its_own_password(server: ServerConnection) -> None:
    with ServerConnection("s-2") as other:
        assert other.address.password != server.address.password
        with pytest.raises(PermissionError):
            EnvConnection(replace(server.address, password=other.address.password), "s-1")


def test_password_is_not_written_anywhere(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    with ServerConnection("s-1") as server:
        EnvConnection(server.address, "s-1").close()
        assert server.address.password not in repr(server.address) + caplog.text


def test_connections_dropped_without_closing(server: ServerConnection) -> None:
    # In a cycle, ZMQ alone would block here forever.
    env: Any = EnvConnection(server.address, "s-1")
    env.itself = env
    env.send("step", {})
    other: Any = ServerConnection("s-2")
    other.itself = other
    threads = threading.active_count()
    del env, other
    gc.collect()
    assert threading.active_count() == threads - 1


def test_no_server() -> None:
    with ServerConnection("s-1") as server:
        address = server.address
    with pytest.raises(TimeoutError, match="didn't answer"):
        EnvConnection(address, "s-1", timeout=0.3)


def test_command_and_reply(server: ServerConnection, pool: ThreadPoolExecutor) -> None:
    with EnvConnection(server.address, "s-1") as env:
        assert env.receive(0) is None
        result = pool.submit(server.command, "set_state", {"state": {"x": 1.0}})
        command = next_command(env)
        assert (command.kind, command.payload) == ("set_state", {"state": {"x": 1.0}})
        env.reply(command, {"state": {"x": 0.5}})
        assert result.result() == {"state": {"x": 0.5}}

        result = pool.submit(server.command, "step")
        env.fail(next_command(env), "no_actions", "there is no action function")
        with pytest.raises(CommandError, match="no_actions: there is no action function") as error:
            result.result()
        assert error.value.code == "no_actions"


def test_late_reply_is_not_given_to_the_next_command(server: ServerConnection, pool: ThreadPoolExecutor) -> None:
    with EnvConnection(server.address, "s-1") as env:
        with pytest.raises(CommandError, match="env 0 didn't reply to pause within 0.05 s") as error:
            server.command("pause", timeout=0.05)
        assert error.value.code == "timeout"
        env.reply(next_command(env), "late")
        result = pool.submit(server.command, "resume")
        env.reply(next_command(env), "right")
        assert result.result() == "right"


def test_commands_reach_the_right_env(server: ServerConnection, pool: ThreadPoolExecutor) -> None:
    with EnvConnection(server.address, "s-1", env=0) as first, EnvConnection(server.address, "s-1", env=1) as second:
        for number, env in ((1, second), (0, first), (1, second)):
            result = pool.submit(server.command, "ping", env=number)
            env.reply(next_command(env), number)
            assert result.result() == number
    with pytest.raises(CommandError, match="env 7 isn't connected"):
        server.command("ping", env=7, timeout=0.05)
