from pathlib import Path
from typing import Any

import pytest
from rlgym_lab.core.connection import CommandError, ServerConnection
from rlgym_lab.core.env_launcher import EnvLauncher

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
