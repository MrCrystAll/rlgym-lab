"""Ties a process to the one that started it, so that none is left behind (ADR 003)."""

import ctypes
import os
import signal
import sys
import threading
import time
from collections.abc import Callable


def die_with_parent(parent: int) -> None:
    """On Linux, ask the kernel to kill this process when the one that started it dies.

    Call it before any code of the user, which could freeze Python. Windows needs nothing here: the
    app puts every process in a job object.

    :param parent: the process id of the parent.
    :type parent: int
    """
    if sys.platform == "linux":
        ctypes.CDLL(None).prctl(1, signal.SIGKILL)  # 1 is PR_SET_PDEATHSIG
        if os.getppid() != parent:  # it died before the call above
            os._exit(1)


def read_stdin_line() -> bytes:
    """Read one line from stdin, and nothing after it.

    :return: the line.
    :rtype: bytes
    """
    line = b""
    while not line.endswith(b"\n"):
        byte = os.read(0, 1)
        if not byte:
            break
        line += byte
    return line


def when_stdin_closes(stop: Callable[[], None], limit: float) -> None:
    """Stop when the parent closes this process's stdin, which means "please stop".

    The pipe is moved off stdin first, so that programs started by the user's code don't get it.

    :param stop: asks the process to stop. It is called from another thread.
    :type stop: Callable[[], None]
    :param limit: how long the process has to end by itself, in seconds, before it is ended.
    :type limit: float
    """
    pipe = os.dup(0)
    nothing = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nothing, 0)
    os.close(nothing)

    def watch() -> None:
        while os.read(pipe, 1024):
            pass
        stop()
        time.sleep(limit)
        os._exit(1)

    threading.Thread(target=watch, name="rlgym-lab stdin", daemon=True).start()
