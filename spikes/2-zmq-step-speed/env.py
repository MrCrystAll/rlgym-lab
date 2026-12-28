"""A Rocket League env and a collector for every ``core.*`` channel. Throwaway spike code."""

from typing import Any

import numpy as np
from rlgym.api import ActionParser, RewardFunction, RLGym
from rlgym.rocket_league.action_parsers import LookupTableAction, RepeatAction
from rlgym.rocket_league.api import Car, GameState, PhysicsObject
from rlgym.rocket_league.done_conditions import AnyCondition, GoalCondition, NoTouchTimeoutCondition, TimeoutCondition
from rlgym.rocket_league.obs_builders import DefaultObs
from rlgym.rocket_league.sim import RocketSimEngine
from rlgym.rocket_league.state_mutators import FixedTeamSizeMutator, KickoffMutator, MutatorSequence

COMPONENTS = 8  # each one gives a raw value and a weighted value


class LoggedReward(RewardFunction):
    """Cheap stand-in for a combined reward that fills ``shared_info["Rewards"]`` (Void-Logging format)."""

    names = [f"Component{i}" for i in range(COMPONENTS)]

    def reset(self, agents, initial_state, shared_info) -> None:
        pass

    def get_rewards(self, agents, state, is_terminated, is_truncated, shared_info) -> dict[Any, float]:
        rewards, parts = {}, {}
        speed = float(state.ball.linear_velocity[1]) / 6000
        for agent in agents:
            value = speed + state.cars[agent].boost_amount / 100
            part = {}
            for i, name in enumerate(self.names):
                part[name] = value * i
                part[f"{name}/Weighted"] = value * i * 0.1
            parts[agent] = part
            rewards[agent] = value
        shared_info["Rewards"] = parts
        shared_info["Metrics"] = {"Ball/Velocity": speed, "Ball/Height": float(state.ball.position[2])}
        return rewards


class KeepEngineActions(ActionParser):
    """Remembers the last parsed actions, as the core's wrapper will."""

    def __init__(self, inner: ActionParser):
        self.inner, self.last = inner, None

    def get_action_space(self, agent):
        return self.inner.get_action_space(agent)

    def reset(self, agents, initial_state, shared_info) -> None:
        self.inner.reset(agents, initial_state, shared_info)

    def parse_actions(self, actions, state, shared_info):
        self.last = self.inner.parse_actions(actions, state, shared_info)
        return self.last


def build_env(team_size: int) -> RLGym:
    return RLGym(
        state_mutator=MutatorSequence(FixedTeamSizeMutator(team_size, team_size), KickoffMutator()),
        obs_builder=DefaultObs(zero_padding=3),
        action_parser=KeepEngineActions(RepeatAction(LookupTableAction(), repeats=8)),
        reward_fn=LoggedReward(),
        transition_engine=RocketSimEngine(),
        termination_cond=GoalCondition(),
        truncation_cond=AnyCondition(TimeoutCondition(300), NoTouchTimeoutCondition(30)),
    )


def nd(a: np.ndarray) -> dict:
    return {"nd": a.dtype.name, "shape": list(a.shape), "data": a.tobytes()}


def physics(p: PhysicsObject) -> dict:
    return {
        "position": p.position.tolist(),
        "linear_velocity": p.linear_velocity.tolist(),
        "angular_velocity": p.angular_velocity.tolist(),
        "quaternion": p.quaternion.tolist(),
    }


CAR_FIELDS = (
    "hitbox_type", "ball_touches", "bump_victim_id", "demo_respawn_timer", "wheels_with_contact", "supersonic_time",
    "boost_amount", "boost_active_time", "handbrake", "is_jumping", "has_jumped", "is_holding_jump", "jump_time",
    "has_flipped", "has_double_jumped", "air_time_since_jump", "flip_time", "is_autoflipping", "autoflip_timer",
    "autoflip_direction",
)


def encode_car(car: Car) -> dict:
    out = {name: getattr(car, name) for name in CAR_FIELDS}
    out["team"] = "orange" if car.team_num else "blue"
    out["on_ground"] = car.on_ground
    out["flip_torque"] = car.flip_torque.tolist()
    out["physics"] = physics(car.physics)
    return out


def encode_state(s: GameState) -> dict:
    """Every field of the state, laid out like the state codec spec's example."""
    return {
        "tick_count": s.tick_count,
        "goal_scored": bool(s.goal_scored),
        "config": {"gravity": s.config.gravity, "boost_consumption": s.config.boost_consumption,
                   "dodge_deadzone": s.config.dodge_deadzone},
        "ball": physics(s.ball),
        "cars": {agent: encode_car(car) for agent, car in s.cars.items()},
        "boost_pad_timers": nd(s.boost_pad_timers),
    }


def plain(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, np.ndarray):
        return nd(value)
    return value


class Context:
    """What a collector is given for one step."""

    __slots__ = ("agents", "state", "obs", "actions", "engine_actions", "rewards", "terminated", "truncated", "info")

    def __init__(self, agents, state, obs, actions, engine_actions, rewards, terminated, truncated, info):
        self.agents, self.state, self.obs, self.actions = agents, state, obs, actions
        self.engine_actions, self.rewards = engine_actions, rewards
        self.terminated, self.truncated, self.info = terminated, truncated, info


def c_actions(c: Context) -> dict:
    if c.actions is None:
        return {"agents": {a: {"action": None, "engine_action": None} for a in c.agents}}
    return {"agents": {a: {"action": nd(c.actions[a]), "engine_action": nd(c.engine_actions[a])} for a in c.agents}}


def c_done(c: Context) -> dict:
    if c.terminated is None:
        return {"agents": {a: {"terminated": None, "truncated": None} for a in c.agents}}
    return {"agents": {a: {"terminated": bool(c.terminated[a]), "truncated": bool(c.truncated[a])} for a in c.agents}}


def c_control(c: Context) -> dict:
    """As if a human player drove the last agent."""
    if c.actions is None:
        return {"agents": {}}
    agent = c.agents[-1]
    return {"agents": {agent: {"engine_action": {
        "original": None, "final": nd(c.engine_actions[agent]), "by": ["human-player"]}}}}


CHANNELS = {
    "core.state": lambda c: {"global": {"state": encode_state(c.state)}},
    "core.obs": lambda c: {"agents": {a: nd(o) for a, o in c.obs.items()}},
    "core.actions": c_actions,
    "core.rewards": lambda c: {"agents": c.rewards or dict.fromkeys(c.agents)},
    "core.done": c_done,
    "core.reward_components": lambda c: {"agents": c.info.get("Rewards", {})},
    "core.shared_info": lambda c: {"global": plain(c.info)},
    "core.control": c_control,
}


def collect(context: Context) -> dict:
    return {name: channel(context) for name, channel in CHANNELS.items()}


def rollout(env: RLGym, steps: int, seed: int = 0):
    """Step the env with random actions, resetting when an episode ends.

    :return: yields ``(episode, t, Context)``; ``t = 0`` is the state after a reset.
    """
    actions = np.random.default_rng(seed).integers(0, 90, size=(steps, 6, 1))
    episode = t = 0
    obs = env.reset()
    agents = env.agents
    env.shared_info.clear()
    yield episode, t, Context(agents, env.state, obs, None, None, None, None, None, env.shared_info)
    for i in range(steps):
        chosen = {agent: actions[i, j] for j, agent in enumerate(agents)}
        obs, rewards, terminated, truncated = env.step(chosen)
        t += 1
        yield episode, t, Context(agents, env.state, obs, chosen, env.action_parser.last, rewards, terminated,
                                  truncated, env.shared_info)
        if any(terminated.values()) or any(truncated.values()):
            episode, t = episode + 1, 0
            obs = env.reset()
            agents = env.agents
            env.shared_info.clear()
            yield episode, t, Context(agents, env.state, obs, None, None, None, None, None, env.shared_info)
