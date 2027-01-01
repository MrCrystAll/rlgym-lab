import copy
import json
import math
import pkgutil
from typing import Any

import numpy as np
import pytest
from rlgym.cartpole import CartPole
from rlgym.cartpole.api import Cart, CartPoleConfig, CartPoleState, Pole
from rlgym_lab.channels import State
from rlgym_lab.core.codec import InvalidStateError, StateCodec
from rlgym_lab.core.discovery import discover_plugins
from rlgym_lab.core.lab_env import LabEnv


def load_codec() -> StateCodec[CartPoleState, Any]:
    """Load it from the manifest, as the env process will."""
    (plugin,) = [plugin for plugin in discover_plugins() if plugin.id == "cartpole"]
    assert plugin.manifest is not None and plugin.reasons == []
    assert plugin.manifest.adapter is not None
    assert pkgutil.resolve_name(plugin.manifest.adapter.state_type) is CartPoleState
    return pkgutil.resolve_name(plugin.manifest.adapter.entry)()


codec = load_codec()


def make_state() -> CartPoleState:
    return CartPoleState(CartPoleConfig(2.4, 0.2), Pole(0.1, 0.5, 0.01, -0.3), Cart(1.0, 0.02, 0.4))


def test_round_trip() -> None:
    data = codec.dump(make_state())
    # Every field of the state has to be here: one that is added to CartPole makes this fail.
    assert data == {
        "config": {"x_threshold": 2.4, "theta_threshold": 0.2},
        "pole": {"mass": 0.1, "length": 0.5, "theta": 0.01, "theta_dot": -0.3},
        "cart": {"mass": 1.0, "x": 0.02, "x_dot": 0.4},
    }
    assert codec.load(json.loads(json.dumps(data))) == make_state()


def test_data_does_not_follow_the_state() -> None:
    state = make_state()
    data = codec.dump(state)
    state.cart.x = 1.0  # the engine changes the same object at every step
    assert data == codec.dump(make_state())


def test_numbers_become_python_floats() -> None:
    state = make_state()
    state.cart.x = np.float32(0.5)  # pyright: ignore[reportAttributeAccessIssue]
    state.cart.x_dot = 0  # as in the engine's base state
    cart = codec.dump(state)["cart"]
    assert cart == {"mass": 1.0, "x": 0.5, "x_dot": 0.0}
    assert {type(value) for value in cart.values()} == {float}


@pytest.mark.parametrize(
    ("part", "field", "value"),
    [
        ("cart", "mass", 0),
        ("pole", "length", -1.0),
        ("config", "x_threshold", 0),
        ("config", "theta_threshold", math.nan),
        ("cart", "x", math.inf),
        ("pole", "theta", math.nan),
        ("cart", "x", "0.5"),
        ("cart", "speed", 1.0),
    ],
)
def test_wrong_data_is_refused(part: str, field: str, value: Any) -> None:
    data = codec.dump(make_state())
    data[part][field] = value
    with pytest.raises(InvalidStateError) as error:
        codec.load(data)
    (reason,) = error.value.reasons
    assert reason.startswith(f"{part}.{field}: ")


def test_limits_can_be_infinite() -> None:
    state = make_state()
    state.config.x_threshold = math.inf
    assert codec.load(codec.dump(state)) == state


def test_every_field_has_a_unit() -> None:
    parts = codec.schema()["$defs"]
    units = {
        f"{name}.{field}": hints["x-unit"]
        for name, part in parts.items()
        for field, hints in part["properties"].items()
    }
    assert len(units) == 9
    assert units["PoleModel.theta_dot"] == "rad/s"


def play(env: Any) -> int:
    """Push the cart to the right until the episode ends.

    :return: the number of steps.
    """
    for steps in range(1, 501):
        _, _, terminated, truncated = env.step({"cart": 1})
        if terminated["cart"] or truncated["cart"]:
            return steps
    raise AssertionError("the episode didn't end")


def test_whole_episodes() -> None:
    events: list[tuple[str, Any]] = []
    env = LabEnv(
        CartPole(),
        lambda kind, payload: events.append((kind, copy.deepcopy(payload))),
        {"core.state": State()},
        codec,
    )
    for _ in range(3):
        events.clear()
        env.reset()
        length = play(env)
        states = [payload["channels"]["core.state"]["global"]["state"] for kind, payload in events if kind == "step"]
        assert len(states) == length + 1  # with the state at t = 0
        assert states[-1] == codec.dump(env.state)
        # The last state is past a limit, and can still be read back.
        last = codec.dump(env.state)
        assert abs(last["cart"]["x"]) > 2.4 or abs(last["pole"]["theta"]) > last["config"]["theta_threshold"]
        assert codec.load(last) == env.state


def test_an_episode_continues_from_recorded_data() -> None:
    first, second = CartPole(), CartPole()
    first.reset()
    second.reset()
    for _ in range(3):
        first.step({"cart": 1})
    second.set_state(codec.load(codec.dump(first.state)))
    assert play(first) == play(second)
    assert first.state == second.state
