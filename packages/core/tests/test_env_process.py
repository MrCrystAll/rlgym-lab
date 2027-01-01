import subprocess
import sys
import textwrap
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from rlgym_lab.core.connection import CommandError, ServerConnection
from rlgym_lab.core.env_launcher import EnvLauncher
from rlgym_lab.core.messages import Message

WAIT = 30  # seconds. Only reached when something is broken

MY_BOT = '''
import ctypes, logging, os, sys, time
from dataclasses import dataclass
from pathlib import Path
from rlgym.api import RLGym

@dataclass
class State:
    x: int = 0

class Parts:
    """Every component of the env, in one object."""
    max_num_agents = 1
    agents = []
    config = {}
    def create_base_state(self): self.state = State(); self.agents = ["bot"]; return self.state
    def set_state(self, state, shared_info): return state
    def step(self, actions, shared_info): self.state.x += actions["bot"]; return self.state
    def close(self): print("closed", flush=True)
    def apply(self, state, shared_info): pass
    def reset(self, *_): pass
    def get_obs_space(self, agent): return "real", 1
    def get_action_space(self, agent): return "discrete", 2
    def build_obs(self, agents, state, shared_info): return {agent: [float(state.x)] for agent in agents}
    def parse_actions(self, actions, state, shared_info): return actions
    def is_done(self, agents, state, shared_info): return {agent: state.x >= 5 for agent in agents}
    def get_rewards(self, agents, *_): return {agent: 1.0 for agent in agents}

def build_env():
    parts = Parts()
    return RLGym(parts, parts, parts, parts, parts, parts)

def choose_actions(obs):
    assert list(obs) == ["bot"]
    return {"bot": 1}

def fail_at_3(obs):
    if obs["bot"] == [3.0]:
        raise RuntimeError("no idea")
    return {"bot": 1}

def leave(obs):
    sys.exit("bye bye")

def freeze(obs):
    """Sleep and keep Python's lock, so that no other thread can run."""
    Path("pid").write_text(str(os.getpid()))
    if sys.platform == "win32":
        ctypes.PyDLL("kernel32").Sleep(60_000)
    else:
        ctypes.PyDLL(None).sleep(60)

def broken_factory():
    raise RuntimeError("no model found")

def not_an_env():
    return 3
'''


class Server:
    """Reads the events all the time, as the real server will."""

    def __init__(self, folder: Path, pool: ThreadPoolExecutor) -> None:
        self.connection = ServerConnection("s-1")
        self.events: list[Message] = []
        self.folder = folder
        self._pool = pool

    def start(self, factory: str = "my_bot:build_env", actions: str | None = None, **options: Any) -> EnvLauncher:
        self.launcher = EnvLauncher(self.connection, factory, self.folder, actions, **options)
        self.reading = self._pool.submit(self._read)
        return self.launcher

    def _read(self) -> None:
        end = time.monotonic() + WAIT
        while time.monotonic() < end:
            event = self.connection.receive(0.05)
            if event is not None:
                self.events.append(event)
                if event.kind == "bye":
                    return
            elif self.launcher.exit_code is not None:
                return
        raise TimeoutError("the env process never ended")

    def wait_for(self, kind: str, check: Callable[[dict[str, Any]], bool] = lambda payload: True) -> dict[str, Any]:
        end = time.monotonic() + WAIT
        while time.monotonic() < end:
            for event in list(self.events):
                if event.kind == kind and check(event.payload):
                    return event.payload
            time.sleep(0.01)
        raise TimeoutError(f"no {kind} in {[event.kind for event in self.events]}")

    def payloads(self, kind: str) -> list[dict[str, Any]]:
        return [event.payload for event in self.events if event.kind == kind]

    def finish(self) -> None:
        assert self.launcher.stop()
        self.reading.result()


@pytest.fixture
def server(tmp_path: Path) -> Iterator[Server]:
    (tmp_path / "my_bot.py").write_text(MY_BOT)
    with ThreadPoolExecutor() as pool:
        server = Server(tmp_path, pool)
        try:
            yield server
        finally:
            server.launcher.stop()
            server.reading.exception()
            server.connection.close()


def test_start_and_stop(server: Server) -> None:
    launcher = server.start()
    hello = server.wait_for("hello")
    assert (hello["agents"], hello["adapter"], hello["spaces"]["obs"]) == (["bot"], None, {"bot": ["real", 1]})
    assert launcher.exit_code is None
    server.finish()
    assert launcher.exit_code == 0
    assert [event.kind for event in server.events] == ["hello", "bye"]  # nothing plays before it is asked
    assert server.events[-1].payload == {"error": None}


def test_commands(server: Server) -> None:
    server.start(actions="my_bot:choose_actions")
    server.wait_for("hello")
    command = server.connection.command
    paused = {"running": True, "playing": False}
    assert command("ping") == {"episode": -1, "t": 0, "running": False, "playing": False}
    assert command("reset") == {"episode": 0, "t": 0, **paused}
    assert command("step") == {"episode": 0, "t": 1, **paused}
    assert command("step", {"n": 3}) == {"episode": 0, "t": 4, **paused}
    assert command("step") == {"episode": 0, "t": 5, "running": False, "playing": False}
    assert command("step") == {"episode": 1, "t": 1, **paused}  # a new episode starts by itself
    assert command("resume")["playing"] is True
    server.wait_for("episode_end", lambda end: end["episode"] == 20)
    assert command("pause")["playing"] is False
    here = command("ping")
    time.sleep(0.05)
    assert command("ping") == here
    server.finish()

    assert server.connection.lost == 0
    ends = server.payloads("episode_end")
    lengths = [end["length"] for end in ends[:-1]]
    assert set(lengths) == {5} and len(lengths) >= 20


def test_refused_commands(server: Server) -> None:
    server.start()
    refused: list[tuple[str, dict[str, Any], str]] = [
        ("step", {}, "no_actions: this env has no action function, so it can't step"),
        ("resume", {}, "no_actions"),
        ("step", {"n": 0}, "invalid_argument: n must be"),
        ("reset", {"now": True}, "invalid_argument: reset: got an unexpected keyword argument 'now'"),
        ("dance", {}, "unknown_command: this env doesn't know the command dance"),
    ]
    for name, arguments, expected in refused:
        with pytest.raises(CommandError, match=expected):
            server.connection.command(name, arguments, timeout=WAIT)
    assert server.connection.command("reset")["episode"] == 0


def test_error_in_the_users_code(server: Server) -> None:
    server.start(actions="my_bot:fail_at_3")
    with pytest.raises(CommandError, match="env_error: RuntimeError: no idea"):
        server.connection.command("step", {"n": 5}, timeout=WAIT)
    log = server.wait_for("log")
    assert log["level"] == "error" and log["message"] == "step failed"
    assert "in fail_at_3" in log["details"]

    # While playing, no command waits for an answer: the env is paused and the log says why.
    assert server.connection.command("reset")["episode"] == 1
    server.connection.command("resume")
    log = server.wait_for("log", lambda log: "paused" in log["message"])
    assert log["message"] == "the env failed and was paused: RuntimeError: no idea"
    assert server.connection.command("ping") == {"episode": 1, "t": 3, "running": True, "playing": False}


@pytest.mark.parametrize(
    ("factory", "actions", "expected"),
    [
        ("my_bto:build_env", None, "the env factory my_bto:build_env can't be loaded: ModuleNotFoundError: No module"),
        ("my_bot:build", None, "the env factory my_bot:build can't be loaded: AttributeError"),
        ("my_bot:broken_factory", None, "the env factory my_bot:broken_factory failed: RuntimeError: no model found"),
        ("my_bot:not_an_env", None, "the env factory my_bot:not_an_env returned a int, not an RLGym"),
        ("my_bot:build_env", "my_bot:choose", "the action function my_bot:choose can't be loaded: AttributeError"),
    ],
)
def test_env_that_can_not_start(server: Server, factory: str, actions: str | None, expected: str) -> None:
    launcher = server.start(factory, actions)
    bye = server.wait_for("bye")
    assert bye["error"].startswith(expected)
    server.finish()
    assert launcher.exit_code == 1
    assert server.payloads("hello") == []


def test_user_code_that_exits(server: Server) -> None:
    launcher = server.start(actions="my_bot:leave")
    server.wait_for("hello")
    with pytest.raises(CommandError, match="timeout"):
        server.connection.command("step", timeout=1)
    assert server.wait_for("bye")["error"] == "SystemExit: bye bye"
    server.finish()
    assert launcher.exit_code == 1


def test_observers_that_can_not_be_loaded(server: Server) -> None:
    server.start(observers=["nobody"])
    assert server.wait_for("probe_disabled") == {"probe": "nobody", "error": "no installed plugin has this observer"}
    assert server.connection.command("reset")["episode"] == 0


def test_wrong_password(server: Server) -> None:
    server.connection.address = replace(server.connection.address, password="wrong")
    launcher = server.start()
    server.reading.result()
    assert launcher.exit_code == 1
    assert server.events == []


def is_running(pid: int) -> bool:
    if sys.platform == "win32":
        command = ["tasklist", "/NH", "/FO", "CSV", "/FI", f"PID eq {pid}"]
        return f'"{pid}"' in subprocess.run(command, capture_output=True, text=True, check=True).stdout
    try:
        return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] != "Z"
    except FileNotFoundError:
        return False


def wait_for_end(pid: int) -> None:
    end = time.monotonic() + WAIT
    while is_running(pid):
        assert time.monotonic() < end, "the process is still there"
        time.sleep(0.1)


def read_pid(folder: Path) -> int:
    end = time.monotonic() + WAIT
    while time.monotonic() < end:
        if (folder / "pid").exists() and (text := (folder / "pid").read_text()):
            return int(text)
        time.sleep(0.05)
    raise TimeoutError("the env process didn't start")


def test_frozen_env_is_killed(server: Server) -> None:
    launcher = server.start(actions="my_bot:freeze")
    with pytest.raises(CommandError, match="timeout"):
        server.connection.command("step", timeout=3)
    pid = read_pid(server.folder)
    assert is_running(pid)
    assert launcher.stop(timeout=0.2) is False
    wait_for_end(pid)


SERVER = """
import os, sys, time
from pathlib import Path
from rlgym_lab.core.connection import ServerConnection
from rlgym_lab.core.env_launcher import EnvLauncher
connection = ServerConnection("s-1")
launcher = EnvLauncher(connection, "my_bot:build_env", Path(sys.argv[1]), "my_bot:note_pid")
connection.command("step", timeout=30)
os._exit(1)
"""


def test_env_ends_when_the_server_crashes(tmp_path: Path) -> None:
    note_pid = """
        def note_pid(obs):
            Path("pid").write_text(str(os.getpid()))
            return {"bot": 1}
        """
    (tmp_path / "my_bot.py").write_text(MY_BOT + textwrap.dedent(note_pid))
    crashed = subprocess.run([sys.executable, "-c", SERVER, str(tmp_path)], timeout=WAIT, check=False)
    assert crashed.returncode == 1
    wait_for_end(read_pid(tmp_path))
