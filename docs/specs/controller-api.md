# Controller API v0

How a module changes what happens in an env. **Sandbox only**: the core refuses controllers in live mode. Decided in [ADR 008](../adr/008-probe-api.md).

A controller can change anything that passes through the env's RLGym components, plus a few things between steps.

## 1. Inside a step: before / after hooks

The core wraps every component of the user's `RLGym` and offers a **before** hook (returns modified arguments) and an **after** hook (returns a modified result) around **every method call**:

```
before(component, method, args)          -> modified args
after(component, method, args, result)   -> modified result
```

The shortcuts cover the common cases and are built on these:

| Env component | Methods with before + after hooks | Shortcuts |
|---|---|---|
| State mutator | `apply` | `on_reset_state` |
| Obs builder | `reset`, `build_obs` | `on_obs` |
| Action parser | `reset`, `parse_actions` | `on_actions` (before), `on_engine_actions` (after) |
| Transition engine | `step`, `set_state`, `create_base_state`, `config` | `on_engine_config` |
| Termination / truncation | `reset`, `is_done` | `on_done` |
| Reward function | `reset`, `get_rewards` | `on_rewards` |
| Shared info provider | `create`, `set_state`, `step` | `on_shared_info` |
| Renderer | `render` | none |

- **Hooks return overrides**, e.g. `{"orange-0": new_engine_action}`. Anything not returned is untouched.
- A hook that changes the state *passed along* changes only what components see, not the simulation. It is recorded like an obs override.
- The **human player** is an ordinary controller: `on_engine_actions` for the agent it is given. The action parser is skipped for that agent, and its policy action is `null`.

## 2. The world itself, between steps

| Action | Effect |
|---|---|
| `ctx.request_set_state(state)` | a **jump**: replaces the world, ends the episode, starts a new linked one. Also the only way to add or remove agents in v0 |
| `ctx.alter_state(fn)` | a **perturbation**: adjusts the world, the episode continues |

Both go through `engine.set_state`, and both record **the state the engine actually applied**, which can differ from the one requested.

## 3. Session flow

- `ctx.pause()`, `ctx.step(n)`, `ctx.reset()`
- **Replacing a whole component** (e.g. the reward function): a recorded event, applied at the next reset so an episode never mixes two.

## 4. Its own UI commands

A controller can register command handlers its UI calls ("place the ball here"): UI → server → env → handler, with the same reply format as `pause`.

## Chaining

When several controllers change the same value, they run in **the order the user sets** at session setup. Each receives the current value and the original:

```
original ──value──▶ controller A ──value + original──▶ controller B ──value──▶ final
```

## Recording: `core.control`

Per agent, per step, only what changed:

```json
{"orange-0": {"engine_action": {
  "original": {"nd": "float32", "shape": [8], "data": "<bytes>"},
  "final":    {"nd": "float32", "shape": [8], "data": "<bytes>"},
  "by": ["human-player", "input-lag"]}}}
```

A value that can't be serialized is marked as modified, with who changed it, but not stored. `core.control` exists only while a controller is loaded, and then can't be turned off.

## Manifest

`[[controllers]]` with `id`, `entry`, `stages` (the hooks it uses). Agents are chosen and the order set at session setup. See [Plugin manifest](plugin-manifest.md).

## Not in v0

- Adding or removing agents mid-episode, except through a jump.
- If an env does it by itself, recordings still cope: a channel has no entry for an absent agent, and the core sends `agent_joined` / `agent_left`.
