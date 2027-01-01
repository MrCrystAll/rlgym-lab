"""Starts and stops env processes, for the server (ADR 003)."""

import os
import subprocess
import sys
from pathlib import Path
from types import TracebackType

from rlgym_lab.core.connection import ServerConnection
from rlgym_lab.core.env_process import STOP_LIMIT, ControllerChoice, EnvSettings
from typing_extensions import Self


class EnvLauncher:
    """One env process, in the same Python as the server.

    Its first events say how the start went: ``hello`` when the env is ready, or ``bye`` with the
    error. What the user's code prints goes where the server's own output goes.

    On Linux, the process is killed when the *thread* that started it ends: start it from one that
    lasts as long as the server.

    :param connection: the connection the env will use. Its events must be read all the time, also
        during :meth:`stop`.
    :type connection: ServerConnection
    :param factory: the function that builds the env, such as ``my_bot.env:build_env``.
    :type factory: str
    :param folder: the folder of the user's project, where ``my_bot`` is found.
    :type folder: Path
    :param actions: the function that chooses the actions, such as ``my_bot.env:choose_actions``.
    :type actions: str | None
    :param observers: the ids of the observers to load, or None for the built-in ``core.*`` ones.
    :type observers: list[str] | None
    :param env: the number of the env in the session.
    :type env: int
    :param run: the run's id.
    :type run: str
    :param controllers: the controllers, in the order they act.
    :type controllers: list[ControllerChoice] | None
    """

    def __init__(
        self,
        connection: ServerConnection,
        factory: str,
        folder: Path,
        actions: str | None = None,
        observers: list[str] | None = None,
        env: int = 0,
        run: str = "run",
        controllers: list[ControllerChoice] | None = None,
    ) -> None:
        settings = EnvSettings(
            os.getpid(),
            connection.address,
            connection.session,
            factory,
            actions,
            observers,
            env,
            run,
            controllers or [],
        )
        # Without this flag, Windows would open a console window next to the app.
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        self._process = subprocess.Popen(
            [sys.executable, "-m", "rlgym_lab.core.env_process"], cwd=folder, stdin=subprocess.PIPE, creationflags=flags
        )
        assert self._process.stdin is not None
        self._stdin = self._process.stdin
        try:
            self._stdin.write(settings.to_line())
            self._stdin.flush()
        except OSError:
            pass  # it already ended: exit_code says so

    @property
    def exit_code(self) -> int | None:
        """The exit code of the process, or None while it runs."""
        return self._process.poll()

    def ask_to_stop(self) -> None:
        """Ask the process to stop, without waiting. It finishes its step, then says ``bye``."""
        try:
            self._stdin.close()
        except OSError:
            pass

    def stop(self, timeout: float = STOP_LIMIT + 1) -> bool:
        """Ask the process to stop, and kill it if it doesn't.

        :param timeout: how long it has to stop, in seconds.
        :type timeout: float
        :return: False if it had to be killed.
        :rtype: bool
        """
        self.ask_to_stop()
        try:
            self._process.wait(timeout)
            return True
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
            return False

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        self.stop()
