"""The process that runs a user's env: ``python -m rlgym_lab.core.env_process``.

The server starts it with :class:`~rlgym_lab.core.env_launcher.EnvLauncher`, in the folder of the
user's project. Its settings come as one line of JSON on stdin, which then stays open: when it
closes, the process stops. They hold the password, so they are not given as arguments, which other
programs can read.
"""

import inspect
import json
import logging
import pkgutil
import sys
import threading
import traceback
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any, TypeVar

from rlgym.api import RLGym
from rlgym_lab.core.codec import InvalidStateError, StateCodec, merge_patch
from rlgym_lab.core.connection import Address, CommandError, EnvConnection
from rlgym_lab.core.controller import Controller, ControllerChain, NamedController
from rlgym_lab.core.discovery import Plugin, discover_plugins
from rlgym_lab.core.hello import describe_env
from rlgym_lab.core.lab_env import LabEnv
from rlgym_lab.core.lifetime import die_with_parent, read_stdin_line, when_stdin_closes
from rlgym_lab.core.messages import Message
from rlgym_lab.core.observer import Observer

_log = logging.getLogger("rlgym_lab.core.env_process")  # __name__ is "__main__" in the process

STOP_LIMIT = 4.0
"""How long the process has to end by itself once its stdin closes, in seconds."""

CONTROL_CHANNEL = "core.control"
"""The channel that can't be turned off, because it tells what changed the env."""

ProbeT = TypeVar("ProbeT")

_IDLE = 0.1  # how often a paused env looks whether it has to stop, in seconds

ChooseActions = Callable[[dict[Any, Any]], dict[Any, Any]]
"""The user's action function: it gets the obs of each agent, and returns the action of each agent."""


@dataclass(frozen=True)
class ControllerChoice:
    """A controller the user added to the sandbox.

    :param id: its id.
    :param agents: the names of the agents it may change, or None for all.
    """

    id: str
    agents: list[str] | None = None


@dataclass(frozen=True)
class EnvSettings:
    """What an env process needs to start.

    :param parent: the process id of the server.
    :type parent: int
    :param address: where the server is.
    :type address: Address
    :param session: the session's id.
    :type session: str
    :param factory: the function that builds the env, such as ``my_bot.env:build_env``.
    :type factory: str
    :param actions: the function that chooses the actions, such as ``my_bot.env:choose_actions``.
    :type actions: str | None
    :param observers: the ids of the observers to load, or None for the built-in ``core.*`` ones.
    :type observers: list[str] | None
    :param env: the number of the env in the session.
    :type env: int
    :param run: the run's id.
    :type run: str
    :param controllers: the controllers, in the order they act.
    :type controllers: list[ControllerChoice]
    """

    parent: int
    address: Address
    session: str
    factory: str
    actions: str | None = None
    observers: list[str] | None = None
    env: int = 0
    run: str = "run"
    controllers: list[ControllerChoice] = field(default_factory=list[ControllerChoice])

    def to_line(self) -> bytes:
        """Write the settings as the line the process reads.

        :return: JSON, with a line end.
        :rtype: bytes
        """
        return json.dumps(asdict(self)).encode() + b"\n"

    @classmethod
    def from_line(cls, line: bytes) -> "EnvSettings":
        """Read what :meth:`to_line` wrote.

        :param line: the line.
        :type line: bytes
        :return: the settings.
        :rtype: EnvSettings
        """
        fields: dict[str, Any] = json.loads(line)
        address = Address(**fields.pop("address"))
        controllers = [ControllerChoice(**choice) for choice in fields.pop("controllers", [])]
        return cls(address=address, controllers=controllers, **fields)


class StartError(Exception):
    """An env that can't be started, with the reason in words the user can read."""


class _LogEvents(logging.Handler):
    """Sends the lab's warnings and errors to the server, as ``log`` events."""

    def __init__(self, connection: EnvConnection) -> None:
        super().__init__(logging.WARNING)
        self._connection = connection
        self._thread = threading.get_ident()

    def emit(self, record: logging.LogRecord) -> None:
        if threading.get_ident() != self._thread:  # a socket belongs to one thread
            sys.stderr.write(self.format(record) + "\n")
            return
        details = "".join(traceback.format_exception(*record.exc_info)) if record.exc_info else None
        self._connection.send(
            "log", {"level": record.levelname.lower(), "message": record.getMessage(), "details": details}
        )


def _load(what: str, name: str) -> Any:
    try:
        return pkgutil.resolve_name(name)
    except Exception as error:  # importing runs the user's code, so anything can happen
        raise StartError(f"the {what} {name} can't be loaded: {type(error).__name__}: {error}") from error


def _build(factory: str) -> RLGym[Any, Any, Any, Any, Any, Any, Any, Any]:
    build = _load("env factory", factory)
    try:
        env = build()
    except Exception as error:
        raise StartError(f"the env factory {factory} failed: {type(error).__name__}: {error}") from error
    if not isinstance(env, RLGym):
        raise StartError(f"the env factory {factory} returned a {type(env).__name__}, not an RLGym")
    try:
        env.reset()  # many engines only know their agents after this
    except Exception as error:
        raise StartError(f"the env can't be reset: {type(error).__name__}: {error}") from error
    return env  # pyright: ignore[reportUnknownVariableType]


def find_adapter(state: Any, plugins: list[Plugin]) -> Plugin | None:
    """Find the installed adapter that handles a state.

    Only the package of the adapter that fits is imported, later. The class of a state is already
    imported, since the state exists.

    :param state: a state of the env.
    :type state: Any
    :param plugins: the installed plugins.
    :type plugins: list[Plugin]
    :return: the adapter, or None if there is none, or several.
    :rtype: Plugin | None
    """
    classes: tuple[type, ...] = type(state).__mro__
    found: list[Plugin] = []
    for plugin in plugins:
        if plugin.reasons or plugin.manifest is None or plugin.manifest.adapter is None:
            continue
        module, _, name = plugin.manifest.adapter.state_type.partition(":")
        kind: Any = sys.modules.get(module)
        for part in name.split("."):
            kind = getattr(kind, part, None)
        if kind in classes:
            found.append(plugin)
    if len(found) > 1:
        names = ", ".join(plugin.distribution for plugin in found)
        _log.warning("several adapters handle the state of this env, so none is used: %s", names)
        return None
    return found[0] if found else None


def _load_codec(adapter: Plugin) -> StateCodec[Any, Any] | None:
    assert adapter.manifest is not None and adapter.manifest.adapter is not None
    try:
        codec = pkgutil.resolve_name(adapter.manifest.adapter.entry)()
        if not isinstance(codec, StateCodec):
            raise TypeError(f"{adapter.manifest.adapter.entry} didn't return a StateCodec")
    except Exception:
        _log.exception("the adapter %s failed, so states are not recorded", adapter.distribution)
        return None
    return codec  # pyright: ignore[reportUnknownVariableType]


def load_observers(ids: list[str] | None, plugins: list[Plugin]) -> tuple[dict[str, Observer], dict[str, str]]:
    """Load observers from the installed plugins.

    :param ids: the ids of the observers, or None for the built-in ``core.*`` ones.
    :type ids: list[str] | None
    :param plugins: the installed plugins.
    :type plugins: list[Plugin]
    :return: the observers by id, and why the others couldn't be loaded.
    :rtype: tuple[dict[str, Observer], dict[str, str]]
    """
    entries = {
        observer.id: observer.entry
        for plugin in plugins
        if plugin.manifest is not None and not plugin.reasons
        for observer in plugin.manifest.observers
    }
    if ids is None:
        ids = [id for id in entries if id.startswith("core.")]
    elif CONTROL_CHANNEL in entries and CONTROL_CHANNEL not in ids:
        ids = [*ids, CONTROL_CHANNEL]  # what changed the env is always recorded
    return _load_probes("observer", Observer, ids, entries)


def load_controllers(
    choices: list[ControllerChoice], plugins: list[Plugin]
) -> tuple[list[NamedController], dict[str, str]]:
    """Load controllers from the installed plugins.

    :param choices: the controllers, in the order they act.
    :type choices: list[ControllerChoice]
    :param plugins: the installed plugins.
    :type plugins: list[Plugin]
    :return: the controllers, in the same order, and why the others couldn't be loaded.
    :rtype: tuple[list[NamedController], dict[str, str]]
    """
    entries = {
        controller.id: controller.entry
        for plugin in plugins
        if plugin.manifest is not None and not plugin.reasons
        for controller in plugin.manifest.controllers
    }
    agents = {choice.id: choice.agents for choice in choices}
    loaded, failed = _load_probes("controller", Controller, list(agents), entries)
    return [NamedController(id, controller, agents[id]) for id, controller in loaded.items()], failed


def _load_probes(
    what: str, kind: type[ProbeT], ids: list[str], entries: dict[str, str]
) -> tuple[dict[str, ProbeT], dict[str, str]]:
    probes: dict[str, ProbeT] = {}
    failed: dict[str, str] = {}
    for id in ids:
        if id not in entries:
            failed[id] = f"no installed plugin has this {what}"
            continue
        try:
            probe = pkgutil.resolve_name(entries[id])()
            if not isinstance(probe, kind):
                raise TypeError(f"{entries[id]} is not a {kind.__name__}")
            probes[id] = probe
        except Exception as error:
            _log.exception("%s can't be loaded", id)
            failed[id] = f"{type(error).__name__}: {error}"
    return probes, failed


class EnvRunner:
    """Plays an env, as the server's commands ask.

    :param env: the env.
    :type env: LabEnv
    :param connection: the connection to the server.
    :type connection: EnvConnection
    :param choose_actions: the user's action function, if there is one.
    :type choose_actions: ChooseActions | None
    :param codec: the codec of the env's state, if there is one.
    :type codec: StateCodec | None
    """

    def __init__(
        self,
        env: LabEnv[Any, Any, Any, Any, Any, Any, Any, Any],
        connection: EnvConnection,
        choose_actions: ChooseActions | None = None,
        codec: StateCodec[Any, Any] | None = None,
    ) -> None:
        self._env = env
        self._connection = connection
        self._choose_actions = choose_actions
        self._codec = codec
        self._obs: dict[Any, Any] = {}
        self._playing = False
        self._stopped = threading.Event()
        self._commands: dict[str, Callable[..., dict[str, Any] | None]] = {
            "ping": self._ping,
            "reset": self._reset,
            "step": self._step,
            "pause": self._pause,
            "resume": self._resume,
            "set_state": self._set_state,
            "alter_state": self._alter_state,
        }

    def stop(self) -> None:
        """End :meth:`run` after the current step. Any thread can call this."""
        self._stopped.set()

    def run(self) -> None:
        """Carry out commands, and play in between, until :meth:`stop`. The env starts paused."""
        while not self._stopped.is_set():
            command = self._connection.receive(0 if self._playing else _IDLE)
            if command is not None:
                self._carry_out(command)
            elif self._playing:
                try:
                    self._advance()
                except Exception as error:
                    self._playing = False
                    _log.exception("the env failed and was paused: %s: %s", type(error).__name__, error)

    def _carry_out(self, command: Message) -> None:
        try:
            if command.kind not in self._commands:
                raise CommandError("unknown_command", f"this env doesn't know the command {command.kind}")
            function = self._commands[command.kind]
            try:
                inspect.signature(function).bind(**command.payload)
            except TypeError as error:
                raise CommandError("invalid_argument", f"{command.kind}: {error}") from error
            result = function(**command.payload) or {}
        except CommandError as error:
            self._connection.fail(command, error.code, error.message)
        except Exception as error:
            _log.exception("%s failed", command.kind)
            self._connection.fail(command, "env_error", f"{type(error).__name__}: {error}")
        else:
            self._connection.reply(command, {**self._env.lab_position, "playing": self._playing, **result})

    def _ping(self) -> None:
        pass

    def _reset(self) -> None:
        self._obs = self._env.reset()

    def _pause(self) -> None:
        self._playing = False

    def _resume(self) -> None:
        self._check_actions()
        self._playing = True

    def _step(self, n: Any = 1) -> None:
        if type(n) is not int or n < 1:
            raise CommandError("invalid_argument", "n must be a whole number, 1 or more")
        self._check_actions()
        for _ in range(n):
            if self._stopped.is_set():
                break
            self._advance()

    def _set_state(self, state: Any = None, patch: Any = None) -> dict[str, Any]:
        codec = self._get_codec()
        self._obs = self._env.set_state(self._read_state(codec, state, patch))
        return {"state": codec.dump(self._env.state)}

    def _alter_state(self, state: Any = None, patch: Any = None) -> dict[str, Any]:
        codec = self._get_codec()
        if not self._env.lab_position["running"]:
            raise CommandError("no_episode", "no episode is running, so there is nothing to alter")
        desired = self._read_state(codec, state, patch)
        try:
            self._env.alter_state(desired)
        except InvalidStateError as error:
            raise CommandError("invalid_state", str(error)) from error
        return {"state": codec.dump(self._env.state)}

    def _get_codec(self) -> StateCodec[Any, Any]:
        if self._codec is None:
            raise CommandError("no_codec", "this env has no adapter for its state, so the state can't be changed")
        return self._codec

    def _read_state(self, codec: StateCodec[Any, Any], state: Any, patch: Any) -> Any:
        """Read the state a command asks for: a whole one, or changes to the current one."""
        if (state is None) == (patch is None):
            raise CommandError("invalid_argument", "give either state or patch")
        if not isinstance(patch if state is None else state, dict):
            raise CommandError("invalid_argument", "state and patch are objects, with the fields of the state")
        try:
            return codec.load(merge_patch(codec.dump(self._env.state), patch) if state is None else state)
        except InvalidStateError as error:
            raise CommandError("invalid_state", str(error)) from error

    def _check_actions(self) -> None:
        if self._choose_actions is None:
            raise CommandError("no_actions", "this env has no action function, so it can't step")

    def _advance(self) -> None:
        """Take one step, in a new episode if the last one is over."""
        assert self._choose_actions is not None
        if not self._env.lab_position["running"]:
            self._reset()
        self._obs = self._env.step(self._choose_actions(self._obs))[0]


def run_env(settings: EnvSettings, connection: EnvConnection) -> None:
    """Build the user's env and play it until the server closes this process's stdin.

    :param settings: the settings.
    :type settings: EnvSettings
    :param connection: the connection to the server.
    :type connection: EnvConnection
    :raises StartError: if the env can't be built.
    """
    stopped = threading.Event()
    runner: EnvRunner | None = None

    def stop() -> None:
        stopped.set()
        if runner is not None:
            runner.stop()

    when_stdin_closes(stop, STOP_LIMIT)
    user_env = _build(settings.factory)
    choose_actions = None if settings.actions is None else _load("action function", settings.actions)
    plugins = discover_plugins()
    adapter = find_adapter(user_env.state, plugins)
    codec = None if adapter is None else _load_codec(adapter)
    observers, failed = load_observers(settings.observers, plugins)
    controllers, not_loaded = load_controllers(settings.controllers, plugins)
    failed.update(not_loaded)
    env = LabEnv(
        user_env, connection.send, observers, codec, settings.run, ControllerChain(controllers) if controllers else None
    )
    try:
        connection.send("hello", describe_env(env, codec, adapter.distribution if adapter and codec else None))
        for id, error in failed.items():
            connection.send("probe_disabled", {"probe": id, "error": error})
        runner = EnvRunner(env, connection, choose_actions, codec)
        if not stopped.is_set():  # it may have been asked to stop while the env was being built
            runner.run()
    finally:
        env.close()


def main() -> int:
    """Run an env process.

    :return: the exit code: 0 after a normal stop, 1 after an error.
    :rtype: int
    """
    settings = EnvSettings.from_line(read_stdin_line())
    die_with_parent(settings.parent)
    connection = EnvConnection(settings.address, settings.session, settings.env)
    log = logging.getLogger("rlgym_lab")
    handler = _LogEvents(connection)
    log.addHandler(handler)
    problem = None
    try:
        run_env(settings, connection)
    except StartError as error:
        problem = str(error)
        _log.error("%s", problem, exc_info=error.__cause__)
    except BaseException as error:  # also sys.exit() in the user's code: the server has to know
        problem = f"{type(error).__name__}: {error}"
        _log.error("the env process stops: %s", problem, exc_info=error)
    finally:
        log.removeHandler(handler)
        connection.close(problem)
    return 0 if problem is None else 1


if __name__ == "__main__":
    sys.exit(main())
