"""The sockets between an env process and the server (ADR 004).

The server waits for connections and the env connects to it, with two sockets: one for the events,
one for the commands and their replies. Both ask for a password (ZMQ's PLAIN), which the server
creates for each session. It isn't encrypted, so it only protects connections within one computer.

A socket belongs to one thread. On each side, events and commands can be handled by two threads.
"""

import logging
import secrets
import threading
import time
import weakref
from dataclasses import dataclass, field
from types import TracebackType
from typing import Any

import zmq
from rlgym_lab.core.messages import Message, MessageWriter
from typing_extensions import Self
from zmq.utils.monitor import recv_monitor_message

_log = logging.getLogger(__name__)

_USER = "rlgym-lab"
# Events that may wait on each side before the env has to. ZMQ's own limit, 1000, would take
# gigabytes of memory with images as obs.
_WAITING = 100
_RETRY = 0.01


class CommandError(Exception):
    """A command that failed.

    :param code: one of the codes of the protocol, such as ``invalid_state``.
    :type code: str
    :param message: what is wrong, in words the user can read.
    :type message: str
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Address:
    """Where and how an env connects to the server.

    :param events: the address for the events.
    :type events: str
    :param commands: the address for the commands.
    :type commands: str
    :param password: the password. It isn't shown when this is printed.
    :type password: str
    """

    events: str
    commands: str
    password: str = field(repr=False)


def _new_context() -> zmq.Context[zmq.Socket[bytes]]:
    context: zmq.Context[zmq.Socket[bytes]] = zmq.Context()
    context.setsockopt(zmq.LINGER, 0)  # closing doesn't wait, unless close() asks for it
    return context


def _address_of(socket: zmq.Socket[bytes]) -> str:
    """Where a socket listens, with the port the system chose."""
    return socket.getsockopt_string(zmq.LAST_ENDPOINT)


def _close_all(
    context: zmq.Context[zmq.Socket[bytes]],
    sockets: list[zmq.Socket[bytes]],
    password_check: threading.Thread | None = None,
) -> None:
    for socket in sockets:
        socket.close()
    context.term()  # the thread of the password check gets an error, and closes its socket
    if password_check is not None:
        password_check.join()


class EnvConnection:
    """The env's side.

    :param address: where the server is.
    :type address: Address
    :param session: the session's id.
    :type session: str
    :param env: the number of the env in the session.
    :type env: int
    :param timeout: how long to wait for the server, in seconds.
    :type timeout: float
    :raises PermissionError: if the server refuses the password.
    :raises TimeoutError: if the server doesn't answer.
    """

    def __init__(self, address: Address, session: str, env: int = 0, timeout: float = 10) -> None:
        self._context = _new_context()
        self._sockets: list[zmq.Socket[bytes]] = []
        # Also closes a connection that was dropped without close(). pyzmq would do it too, but it
        # can block Python forever.
        self._close = weakref.finalize(self, _close_all, self._context, self._sockets)
        self._events_out = MessageWriter(session, env)
        self._replies_out = MessageWriter(session, env)
        try:
            self._events = self._connect(zmq.PUSH, address.events, address.password, env, timeout)
            self._commands = self._connect(zmq.DEALER, address.commands, address.password, env, timeout)
        except BaseException:
            self._close()
            raise

    def _connect(self, kind: int, address: str, password: str, env: int, timeout: float) -> zmq.Socket[bytes]:
        socket = self._context.socket(kind)
        self._sockets.append(socket)
        socket.set_hwm(_WAITING)
        socket.plain_username = _USER.encode()
        socket.plain_password = password.encode()
        socket.setsockopt(zmq.ROUTING_ID, str(env).encode())
        # ZMQ connects in the background and never says that it failed: a wrong password would look
        # like a server that never reads.
        monitor = socket.get_monitor_socket()
        socket.connect(address)
        end = time.monotonic() + timeout
        try:
            while monitor.poll(max(0, int((end - time.monotonic()) * 1000))):
                event = recv_monitor_message(monitor)["event"]
                if event == zmq.EVENT_HANDSHAKE_SUCCEEDED:
                    return socket
                if event == zmq.EVENT_HANDSHAKE_FAILED_AUTH:
                    raise PermissionError("the server refused the password")
        finally:
            socket.disable_monitor()
            monitor.close()
        raise TimeoutError(f"the server didn't answer at {address} within {timeout:g} s")

    def send(self, kind: str, payload: dict[str, Any]) -> None:
        """Send an event. It waits when the server is late, so no event is ever dropped.

        This is the ``emit`` of a :class:`~rlgym_lab.core.lab_env.LabEnv`.

        :param kind: the kind of event.
        :type kind: str
        :param payload: plain values. They can change as soon as this returns.
        :type payload: dict[str, Any]
        """
        self._events.send_multipart(self._events_out.write(kind, payload)[1])

    def receive(self, timeout: float | None = None) -> Message | None:
        """Get the next command. Each one needs a :meth:`reply` or a :meth:`fail`.

        :param timeout: how long to wait, in seconds. 0 only looks, None waits for as long as needed.
        :type timeout: float | None
        :return: the command: its name is ``kind``, its arguments are ``payload``. None if there isn't one.
        :rtype: Message | None
        """
        if not self._commands.poll(None if timeout is None else int(timeout * 1000)):
            return None
        return Message.read(self._commands.recv_multipart())

    def reply(self, command: Message, result: Any = None) -> None:
        """Say that a command was done.

        :param command: the command.
        :type command: Message
        :param result: what it gives back, in plain values.
        :type result: Any
        """
        self._answer({"id": command.seq, "ok": True, "result": result})

    def fail(self, command: Message, code: str, message: str) -> None:
        """Say that a command failed.

        :param command: the command.
        :type command: Message
        :param code: one of the codes of the protocol, such as ``invalid_state``.
        :type code: str
        :param message: what is wrong, in words the user can read.
        :type message: str
        """
        self._answer({"id": command.seq, "ok": False, "error": {"code": code, "message": message}})

    def _answer(self, payload: dict[str, Any]) -> None:
        self._commands.send_multipart(self._replies_out.write("reply", payload)[1])

    def close(self, error: str | None = None, timeout: float = 5) -> None:
        """Say ``bye`` and close, once the server has what was sent.

        :param error: why the env stops, if something went wrong.
        :type error: str | None
        :param timeout: how long to wait for that, in seconds.
        :type timeout: float
        """
        if not self._close.alive:
            return
        self._events.sndtimeo = int(timeout * 1000)
        try:
            self.send("bye", {"error": error})
        except zmq.Again:
            _log.warning("the server stopped reading: the last events are lost")
        for socket in self._sockets:
            socket.linger = int(timeout * 1000)
        self._close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        self.close()


class _PasswordCheck(threading.Thread):
    """Answers ZMQ, which asks whether to accept each new connection (https://rfc.zeromq.org/spec/27/).

    pyzmq has a class for this, but on Windows it only works with tornado installed, and it writes
    the passwords to its debug log. If this thread ever stops, ZMQ refuses everyone.
    """

    def __init__(self, context: zmq.Context[zmq.Socket[bytes]], password: str) -> None:
        super().__init__(name="rlgym-lab password check", daemon=True)
        self._password = password.encode()
        self._socket = context.socket(zmq.REP)
        self._socket.bind("inproc://zeromq.zap.01")  # the name is ZMQ's

    def run(self) -> None:
        try:
            while True:
                version, request, _domain, _address, _id, mechanism, *credentials = self._socket.recv_multipart()
                accepted = (
                    mechanism == b"PLAIN"
                    and len(credentials) == 2
                    and secrets.compare_digest(credentials[1], self._password)
                )
                status = (b"200", b"OK") if accepted else (b"400", b"wrong password")
                self._socket.send_multipart([version, request, *status, b"", b""])
        except zmq.ContextTerminated:
            pass
        finally:
            self._socket.close()


class ServerConnection:
    """The server's side, for the envs of one session.

    Keep reading the events while a command waits for its reply: an env whose events aren't read
    waits too, and doesn't see the command.

    :param session: the session's id.
    :type session: str
    :param host: the network address to listen on. Ports are chosen by the system.
    :type host: str
    """

    def __init__(self, session: str, host: str = "127.0.0.1") -> None:
        self.session = session
        self.lost = 0
        """How many events never arrived, found from the gaps in their numbers. It should stay 0."""
        password = secrets.token_urlsafe(32)
        self._context = _new_context()
        self._sockets: list[zmq.Socket[bytes]] = []
        password_check = _PasswordCheck(self._context, password)
        self._close = weakref.finalize(self, _close_all, self._context, self._sockets, password_check)
        password_check.start()
        try:
            self._events = self._listen(zmq.PULL, host)
            self._commands = self._listen(zmq.ROUTER, host)
            self._commands.router_mandatory = 1  # an error, instead of silence, for an env that isn't there
        except BaseException:
            self.close()
            raise
        self.address = Address(_address_of(self._events), _address_of(self._commands), password)
        self._next: dict[int, int] = {}
        self._writers: dict[int, MessageWriter] = {}
        self._lock = threading.Lock()

    def _listen(self, kind: int, host: str) -> zmq.Socket[bytes]:
        socket = self._context.socket(kind)
        self._sockets.append(socket)
        socket.set_hwm(_WAITING)
        socket.plain_server = 1
        socket.zap_domain = b"rlgym-lab"
        socket.bind(f"tcp://{host}:*")
        return socket

    def receive(self, timeout: float | None = None) -> Message | None:
        """Get the next event.

        :param timeout: how long to wait, in seconds. 0 only looks, None waits for as long as needed.
        :type timeout: float | None
        :return: the event, or None if there isn't one.
        :rtype: Message | None
        :raises ProtocolError: if it can't be read, such as when the env uses another version.
        """
        if not self._events.poll(None if timeout is None else int(timeout * 1000)):
            return None
        event = Message.read(self._events.recv_multipart())
        missing = event.seq - self._next.get(event.env, 0)
        if missing:
            self.lost += max(0, missing)
            _log.error("env %s: %s events are missing before %s %s", event.env, missing, event.kind, event.seq)
        self._next[event.env] = event.seq + 1
        return event

    def command(self, name: str, arguments: dict[str, Any] | None = None, env: int = 0, timeout: float = 10) -> Any:
        """Send a command to an env and wait for its reply. Threads that call this take turns.

        :param name: the command, such as ``set_state``.
        :type name: str
        :param arguments: its arguments, in plain values.
        :type arguments: dict[str, Any] | None
        :param env: the number of the env.
        :type env: int
        :param timeout: how long to wait, in seconds.
        :type timeout: float
        :return: the result of the command.
        :rtype: Any
        :raises CommandError: if the env says that it failed, or doesn't reply in time. After a
            ``timeout``, the env may still carry out the command.
        """
        with self._lock:
            end = time.monotonic() + timeout
            number, frames = self._writers.setdefault(env, MessageWriter(self.session, env)).write(
                name, arguments or {}
            )
            target = str(env).encode()
            while True:
                try:
                    self._commands.send_multipart([target, *frames], zmq.DONTWAIT)
                    break
                except zmq.ZMQError as error:
                    if error.errno not in (zmq.EHOSTUNREACH, zmq.EAGAIN):
                        raise
                    if time.monotonic() >= end:
                        raise CommandError("timeout", f"env {env} isn't connected, or doesn't read") from None
                    time.sleep(_RETRY)
            while self._commands.poll(max(0, int((end - time.monotonic()) * 1000))):
                sender, *reply = self._commands.recv_multipart()
                answer = Message.read(reply).payload
                if sender != target or answer["id"] != number:
                    continue  # the late reply to a command that already timed out
                if answer["ok"]:
                    return answer["result"]
                raise CommandError(answer["error"]["code"], answer["error"]["message"])
            raise CommandError("timeout", f"env {env} didn't reply to {name} within {timeout:g} s")

    def close(self) -> None:
        """Stop listening. Events that weren't read are dropped.

        No other thread may be using the connection anymore.
        """
        self._close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        self.close()
