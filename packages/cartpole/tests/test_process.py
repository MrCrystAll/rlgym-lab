from pathlib import Path
from typing import Any

import pytest
from rlgym_lab.core.connection import CommandError, ServerConnection
from rlgym_lab.core.env_launcher import EnvLauncher
from rlgym_lab.core.env_process import ControllerChoice

MY_BOT = """
import random
from rlgym.cartpole import CartPole

def build_env():
    return CartPole()

def choose_actions(obs):
    return {agent: random.randint(0, 1) for agent in obs}
"""


def test_whole_episodes_from_another_process(tmp_path: Path) -> None:
    (tmp_path / "my_bot.py").write_text(MY_BOT)
    episodes: list[list[dict[str, Any]]] = []
    lengths: list[int] = []
    hello: dict[str, Any] = {}
    formats: dict[str, Any] = {}
    with ServerConnection("s-1") as server:
        with EnvLauncher(server, "my_bot:build_env", tmp_path, "my_bot:choose_actions") as env:
            while True:
                event = server.receive(30)
                assert event is not None
                if event.kind == "hello":
                    hello = event.payload
                    server.command("resume")
                elif event.kind == "channels":
                    formats = event.payload
                elif event.kind == "episode_start":
                    episodes.append([])
                elif event.kind == "step":
                    episodes[-1].append(event.payload)
                elif event.kind == "episode_end":
                    lengths.append(event.payload["length"])
                    if len(lengths) == 20:
                        env.ask_to_stop()
                elif event.kind == "bye":
                    assert event.payload == {"error": None}
                    break
        assert server.lost == 0
        assert env.exit_code == 0

    assert hello["state_codec"] == "cartpole/state@1"
    assert hello["adapter"]["name"] == "rlgym-lab-cartpole"
    assert formats["core.state"] == {"global": {"state": "codec:cartpole/state@1"}}
    assert len(lengths) == len(episodes) >= 20
    for number, (steps, length) in enumerate(zip(episodes, lengths, strict=True)):
        assert [(step["episode"], step["t"]) for step in steps] == [(number, t) for t in range(length + 1)]
        for step in steps:
            state = step["channels"]["core.state"]["global"]["state"]
            obs = [state["cart"]["x"], state["cart"]["x_dot"], state["pole"]["theta"], state["pole"]["theta_dot"]]
            assert step["channels"]["core.obs"]["agents"] == {"cart": obs}
    for steps in episodes[:20]:
        assert steps[-1]["channels"]["core.done"]["agents"]["cart"]["terminated"] is True


def test_change_the_state_from_another_process(tmp_path: Path) -> None:
    (tmp_path / "my_bot.py").write_text(MY_BOT)
    with (
        ServerConnection("s-1") as server,
        EnvLauncher(server, "my_bot:build_env", tmp_path, "my_bot:choose_actions"),
    ):
        server.command("reset", timeout=30)
        jump = server.command("set_state", {"patch": {"pole": {"theta": 0.1}, "cart": {"x": 50.0}}})
        assert (jump["episode"], jump["t"]) == (1, 0)
        assert jump["state"]["pole"]["theta"] == 0.1
        assert jump["state"]["cart"]["x"] == 2.4  # the engine keeps the cart inside its limit
        push = server.command("alter_state", {"patch": {"cart": {"x": 0.0, "x_dot": 1.5}}})
        assert (push["episode"], push["t"], push["state"]["cart"]["x_dot"]) == (1, 0, 1.5)
        assert server.command("step")["t"] == 1
        # The whole state from a recording.
        assert server.command("set_state", {"state": jump["state"]})["state"] == jump["state"]
        with pytest.raises(CommandError, match=r"invalid_state: cart\.mass"):
            server.command("set_state", {"patch": {"cart": {"mass": -1.0}}})


PLUGIN = """
from rlgym_lab.core.controller import Controller

class Right(Controller):
    def on_engine_actions(self, ctx, engine_actions):
        return dict.fromkeys(ctx.agents, 1)
"""

MANIFEST = """
[plugin]
id = "always-right"
kind = "module"
name = "Always right"

[compat]
core = ">=0.0.1"

[[controllers]]
id = "right"
entry = "always_right:Right"
"""


def test_controller_from_a_plugin(tmp_path: Path) -> None:
    (tmp_path / "my_bot.py").write_text(MY_BOT.replace("random.randint(0, 1)", "0"))
    (tmp_path / "always_right").mkdir()
    (tmp_path / "always_right" / "__init__.py").write_text(PLUGIN)
    (tmp_path / "always_right" / "rlgym_lab.toml").write_text(MANIFEST)
    info = tmp_path / "always_right-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: always-right\nVersion: 1.0\n")
    (info / "entry_points.txt").write_text("[rlgym_lab.plugins]\nalways-right = always_right\n")
    (info / "RECORD").write_text("always_right/__init__.py,,\nalways_right/rlgym_lab.toml,,\n")
    controllers = [ControllerChoice("right", ["cart"]), ControllerChoice("missing")]
    with (
        ServerConnection("s-1") as server,
        EnvLauncher(
            server, "my_bot:build_env", tmp_path, "my_bot:choose_actions", ["core.actions"], controllers=controllers
        ),
    ):
        server.command("step", timeout=30)
        server.command("alter_state", {"patch": {"cart": {"x": 1.0}}})
        server.command("step")
        events: list[tuple[str, Any]] = []
        while (event := server.receive(0.5)) is not None:
            events.append((event.kind, event.payload))
    disabled = [payload for kind, payload in events if kind == "probe_disabled"]
    assert disabled == [{"probe": "missing", "error": "no installed plugin has this controller"}]
    formats = [payload for kind, payload in events if kind == "channels"][-1]
    assert formats["core.control"] == {"agents": "map<str,any>", "global": "map<str,any>"}
    steps = [payload["channels"] for kind, payload in events if kind == "step"]
    assert [set(step) for step in steps] == [{"core.actions"}] + [{"core.actions", "core.control"}] * 2
    assert steps[1]["core.actions"]["agents"]["cart"] == {"action": 0, "engine_action": 1}
    assert steps[1]["core.control"] == {
        "agents": {"cart": {"engine_action": {"original": 0, "final": 1, "by": ["right"]}}}
    }
    altered = steps[2]["core.control"]["global"]["alter_state"]
    assert (altered["final"]["cart"]["x"], altered["by"]) == (1.0, ["user"])
    assert [payload for kind, payload in events if kind == "log"] == []
