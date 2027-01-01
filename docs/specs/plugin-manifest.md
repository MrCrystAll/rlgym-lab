# Plugin manifest v0: `rlgym_lab.toml`

One format for every kind of plugin: UI modules, env adapters and policy formats. Decided in [ADR 007](../adr/007-plugin-discovery.md).

## Discovery

The plugin's `pyproject.toml` registers it under the `rlgym_lab.plugins` entry point, and `rlgym_lab.toml` sits at the package root. The core reads the file through `importlib.metadata`, **without importing the package**. Backend, observers, controllers and UI load only once the plugin is enabled.

The entry point's name is the plugin id, and its value is the import name of the package that contains `rlgym_lab.toml` (a package, not a module or an object):

```toml
[project.entry-points."rlgym_lab.plugins"]
state-setter = "rlgym_lab.state_setter"
```

Version, authors and license come from pip metadata and are never written in the manifest.

## Sections

| Section | Used by | Contents |
|---|---|---|
| `[plugin]` | every plugin | `id`, `kind` (`module` / `adapter` / `policy_format`), `name`, `description`, `icon`, `docs` |
| `[compat]` | every plugin | `core` range; `schema` range (if it reads recordings); `sdk` range (if it has a UI) |
| `[capabilities]` | modules | `requires` / `any_of` / `optional`: modes, channels, topics, UI pieces. See [Capabilities](capabilities.md) |
| `[provides]` | modules | topics and UI pieces other modules can use, with versions. Channels are listed from the observers |
| `[backend]` | modules | `entry`: factory for API routes + command handlers |
| `[[observers]]` | modules | `id`, `entry`. Optional *collect* + *process*; the channel is named after the plugin id. Only `rlgym-lab-channels` may use ids starting with `core.`, one observer per `core.*` channel, and each channel then has its observer's id |
| `[[controllers]]` | modules | `id`, `entry`, `stages` (hooks used). Agents chosen and order set at session setup |
| `[ui]` | modules | `remote_entry`, `exposed` (a file with a `mount` function, or an element tag. See [Module UIs](#module-uis)), `placement` (`tab` / `panel`), `title` |
| `[adapter]` | env adapters | `state_type` (`module:Class`, the state it handles), `entry` (a class or function called without arguments that returns the [codec](state-codec.md)). The core sees for itself whether the env has a renderer. Device inputs come in a later phase |
| `[[converters]]` | env adapters | `id`, `version`, `type` (`module:Class`), `entry`. Turns a custom obs, action or reward type into plain data ([ADR 018](../adr/018-value-converters.md)). An adapter may contain only converters |
| `[policy_format]` | policy formats | format name, loader `entry`, exporters |
| `[settings]`, `[mcp]` | later | reserved names, not in v0 |

## Rules

A plugin that breaks one of these is listed as *incompatible*, with the reason.

- **Plugin ids** use lowercase letters and digits, separated by `-`, `_` or `.`, because they appear in web addresses and capability names. `core` and ids starting with `core.` are reserved for the built-in channels and topics.
- **Unknown names are errors**, for sections and for keys, so a misspelled `requires` is never ignored. The `core` range is checked first: a manifest written for a newer core is reported as needing that version.
- **A section can only be used by the kinds of plugin listed above.** For example, `[backend]` in an env adapter is an error.
- **Plugins may not depend on each other in a loop.** Dependencies in `requires`, `any_of` and `optional` all count, because providers' processors run first and a loop has no valid order. See [Capabilities](capabilities.md#dependencies-between-modules).

## Module UIs

- **An Angular UI must expose a `mount` function.** The shell calls it with an element to fill and the SDK's context. It starts the UI as its own small Angular app, and returns an object with `destroy()`, which the shell calls when the UI closes.
- The shell never creates a module's component itself: that only works when both use the same copy of Angular, so it would break at each new major version.
- **Declare a range for Angular** (`^22.2.0`), not an exact version. When it accepts the shell's version, Angular is shared; otherwise the module uses the copy in its wheel.
- Data from the shell comes as RxJS streams. Signals don't cross between two copies of Angular.
- **A UI without Angular** can be a web component: `remote_entry` is its script and `exposed` its element tag.

Tested in [spike 3](https://github.com/MrCrystAll/rlgym-lab/blob/master/spikes/3-native-federation/README.md).

## Example: the state setter

```toml
[plugin]
id = "state-setter"
kind = "module"
name = "State setter"

[compat]
core = ">=0.1,<0.2"
sdk = ">=0.1,<0.2"

[capabilities]
requires = ["mode.sandbox", "env.state_codec"]
optional = ["env.renderer"]

[provides]
ui = ["editor@1"]

[backend]
entry = "rlgym_lab.state_setter.backend:create"

[[controllers]]
id = "setter"
entry = "rlgym_lab.state_setter.probes:StateSetter"

[ui]
remote_entry = "ui/remoteEntry.json"
exposed = "./mount"
placement = "tab"
title = "State setter"
```

## Example: an env adapter

```toml
[plugin]
id = "cartpole"
kind = "adapter"
name = "CartPole"

[compat]
core = ">=0.1,<0.2"

[adapter]
state_type = "rlgym.cartpole.api.state:CartPoleState"
entry = "rlgym_lab.cartpole:CartPoleCodec"
```

## Example: an env adapter with only a converter

```toml
[plugin]
id = "my-env"
kind = "adapter"
name = "My env"

[compat]
core = ">=0.1,<0.2"

[[converters]]
id = "my-env/action"
version = 1
type = "my_bot.types:MyAction"
entry = "rlgym_lab_my_env.converters:ActionConverter"
```

## Example: the human player (capabilities only)

```toml
[plugin]
id = "human-player"
kind = "module"

[compat]
core = ">=0.1,<0.2"

[capabilities]
requires = ["mode.sandbox", "env.multi_agent"]
any_of = [["input.keyboard", "input.gamepad"]]
optional = ["policy.*"]
```
