# Controller API v0

How a module changes what happens in an env. **Sandbox only**: the core refuses controllers in live mode. Decided in [ADR 008](../adr/008-probe-api.md).

A controller can change anything that passes through the env's RLGym components, plus a few things between steps.

## 1. Inside a step: before / after hooks

The core wraps every component of the user's `RLGym` and offers a **before** hook (returns modified arguments) and an **after** hook (returns a modified result) around **every method call**:

```
before(ctx, args)          -> modified args
after(ctx, args, result)   -> modified result
```

`ctx` tells where the hook is called:

| Field | Content |
|---|---|
| `component`, `method` | the call, such as `obs_builder` and `build_obs`. Components have the name of their attribute in `RLGym` |
| `original` | the value before any controller changed it |
| `agents` | the agents this controller was given, among those in the env now |
| `episode`, `t` | the step being made. `t` is 0 while an episode starts |
| `state`, `shared_info`, `codec`, `env` | the engine's state, the env's shared info, the state's codec (or none) and the user's env |

`args` has the arguments by the name they have in `rlgym.api`.

The shortcuts cover the common cases and are built on these: by default, `before` and `after` call the shortcut of the method. A controller that has its own `before` or `after` and also uses shortcuts calls `super().before(…)` or `super().after(…)`:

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

Every shortcut receives `ctx` and the value:

```python
class AlwaysRight(Controller):
    def on_engine_actions(self, ctx, engine_actions):
        return dict.fromkeys(ctx.agents, 1)
```

- **Hooks return overrides**, e.g. `{"orange-0": new_engine_action}`. Anything not returned is untouched, and `None` changes nothing. A value that isn't per agent, such as a state or the shared info, is returned whole.
- **Hooks return new values.** They never change those they receive, since the env may keep them. The state in `on_reset_state` is the exception: it may be changed in place, then returned.
- `on_done` is called for each condition: `ctx.component` is `termination_cond` or `truncation_cond`.
- Agents are named by their [text names](observers.md#names-of-the-agents), except in `shared_info`.
- A hook that changes the state *passed along* changes only what components see, not the simulation. It is recorded like an obs override.
- The **human player** is an ordinary controller: `on_engine_actions` for the agent it is given. The action parser is skipped for that agent, and its policy action is `null`.

### Lifecycle

- `reset()` is called before each new episode, and before any hook of it. This is where a controller forgets the previous one, such as the actions an input-lag controller holds.
- `close()` is called once, when the env closes or the controller is turned off.
- A controller that raises an error, or changes an agent it wasn't given, is **turned off** with a `probe_disabled` event. What it changed in that call is dropped, and the env keeps running.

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

## Several controllers

**An env has one controller.** Using several means giving it a controller made of others, which decides what to do with them. The lab never imposes an order.

`ControllerChain` is the ready-made one: it calls its controllers in series, and each receives what the previous one returned. The lab uses it for the controllers chosen at session setup, in the order the user sets.

```
original ──value──▶ controller A ──value + original──▶ controller B ──value──▶ final
```

Anyone can write another one, with the same public API:

```python
class TakeTurns(Controller):
    def __init__(self, first, second):
        self.controllers = [first, second]

    def after(self, ctx, args, result):
        return self.controllers[ctx.episode % 2].after(ctx, args, result)
```

- Such a controller calls the methods of its own ones, `reset` and `close` included, and passes `ctx` on.
- `ctx.merge_args` and `ctx.merge_result` apply what a hook returned to the current value, e.g. to give it to the next controller.
- **`NamedController(id, controller, agents)`** wraps one controller: it limits it to its agents, credits it in `core.control`, and turns only this one off if it fails. Without it, the controller that contains it is credited, and turned off. The controllers chosen at session setup are always wrapped.
- They can be nested. A limit on agents also holds for every controller inside.

## Recording: `core.control`

Per step, only what changed. Values that belong to no agent are under `global`:

```json
{"agents": {"orange-0": {"engine_action": {
   "original": {"nd": "float32", "shape": [8], "data": "<bytes>"},
   "final":    {"nd": "float32", "shape": [8], "data": "<bytes>"},
   "by": ["human-player", "input-lag"]}}},
 "global": {"alter_state": {
   "original": {"...": "codec output"},
   "final":    {"...": "codec output"},
   "by": ["user"]}}}
```

| Under | Names |
|---|---|
| `agents` | `action`, `engine_action`, `obs`, `reward`, `terminated`, `truncated` |
| `global` | `reset_state`, `state`, `shared_info`, `alter_state` |

- Any other value is named after its call, e.g. `reward_fn.get_rewards.state` for the state that only the reward function sees.
- If a value changes several times in a step, `original` is the first one and `final` the last.
- **An `alter_state` is in the step after it**, even without a controller. `by` is `user` for the command. If the episode ends before that step, it isn't recorded.
- `by` has the ids of the controllers that changed it, in the order they did. One without an id is there under the name of its class.
- A value that can't be serialized is left out: `original` or `final` is then missing, but `by` always says who changed it. `original` is also missing if the controller changed the value in place.
- Changes made while rendering are not recorded: they belong to no step.
- `core.control` is present only at the steps where something changed, and can't be turned off. Its format is `map<str,any>`, because its values depend on what was changed.

## Manifest

`[[controllers]]` with `id`, `entry`, `stages` (the hooks it uses). Agents are chosen and the order set at session setup. See [Plugin manifest](plugin-manifest.md).

## Not in v0

- Adding or removing agents mid-episode, except through a jump.
- If an env does it by itself, recordings still cope: a channel has no entry for an absent agent, and the core sends `agent_joined` / `agent_left`.
