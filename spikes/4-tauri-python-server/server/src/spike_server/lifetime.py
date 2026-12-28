"""Tie a process to its parent. Throwaway spike code."""

import ctypes
import os
import signal
import sys
import threading
from collections.abc import Callable


def die_with_parent(parent: int) -> None:
    """On Linux, ask the kernel to kill this process when its parent dies.

    Windows needs nothing here: the app puts the whole tree in a job object.

    :param parent: pid of the expected parent.
    :type parent: int
    """
    if sys.platform == "linux" and "SPIKE_NAIVE" not in os.environ:
        ctypes.CDLL(None).prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG
        if os.getppid() != parent:  # it died before the call above
            os._exit(1)


def on_stdin_closed(callback: Callable[[], None]) -> None:
    """Call back when the app closes our stdin, which means "please stop".

    The pipe is moved off stdin first, so that programs started by plugins don't inherit it.
    """
    pipe = os.dup(0)
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)

    def watch() -> None:
        while os.read(pipe, 1024):
            pass
        callback()

    threading.Thread(target=watch, daemon=True).start()


def freeze() -> None:
    """Sleep without releasing the GIL: no other Python thread runs any more."""
    if sys.platform == "win32":
        ctypes.PyDLL("kernel32").Sleep(3_600_000)
    else:
        ctypes.PyDLL(None).sleep(3600)
