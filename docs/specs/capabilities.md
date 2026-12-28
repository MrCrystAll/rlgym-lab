# Capabilities v0

When a module can be used, and how modules depend on each other. Decided in [ADR 009](../adr/009-capability-model.md).

## Names

| Group | Provided by | Examples |
|---|---|---|
| `env.*` | env introspection + the env adapter | `env.multi_agent` (from `max_num_agents > 1`), `env.state_codec`, `env.renderer`, `env.reversible.actions` |
| `mode.*` | the core | `mode.sandbox`, `mode.replay`, `mode.live` |
| `channel.*` | the channels a session or recording has | `channel.core.state`, `channel.core.obs`, `channel.touch-tracker` |
| `input.*` | the adapter's device inputs | `input.keyboard`, `input.gamepad` |
| `policy.<format>` | installed policy-format plugins | `policy.rlgym-learn-ppo` |
| `topic.<id>/<name>` | other plugins' processors | `topic.reward-breakdown/live` |
| `ui.<id>/<name>` | other plugins' exposed UI pieces | `ui.state-setter/editor@1` |

**`env.reversible.<value>`** (`obs`, `actions`, `engine_actions`, `rewards`) means recorded or edited values can be sent back into the env: they are plain already, or their [converter](../adr/018-value-converters.md) is reversible. It is known once the `channels` event has announced the format.

A capability can carry a version where it matters (`@1`, or the codec version on `env.state_codec`).

## What a module declares

In its [`rlgym_lab.toml`](plugin-manifest.md):

- `requires`: all must be present, or the module is greyed out
- `any_of`: at least one per group
- `optional`: used if present; without it the module has fewer features
- `[provides]`: topics and UI pieces it offers. Channels are listed automatically from its observers.

## When it is checked

1. **Discovery** (the app reads the manifest; no plugin code runs): core version range, required plugins, cycles. Result: *installed* or *incompatible*, with a reason.
2. **Every context change** (an env or a recording is opened, the mode changes): the core rebuilds what is provided. Each module is *enabled* or *greyed out*, with a reason ("needs an env with more than one agent").

## Dependencies between modules

- Through `topic.*` (another module's processed results) and `ui.*` (another module's UI piece, loaded by the SDK by capability name).
- pip installs the code; the manifest says what must be **available**.
- Cycles are refused at discovery. Providers' processors run before the processors that use their topics.
- If a provider is off, its dependents are greyed out with the reason.
- Not in v0: calling another module's backend directly.

## Examples

| Module | requires | any_of | optional |
|---|---|---|---|
| Human player | `mode.sandbox`, `env.multi_agent` | `input.keyboard` \| `input.gamepad` | `policy.*` (play against a bot) |
| State setter | `mode.sandbox`, `env.state_codec` | | `env.renderer` |
| Step analyzer | `mode.replay`, `channel.core.state` | | `channel.core.obs`, `channel.core.reward_components` |
