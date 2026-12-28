# Specs (v0 drafts)

These pages define the contracts between the parts of rlgym-lab. They are drafts until Phase 0 ends; after that, changes follow the versioning rules in [ADR 014](../adr/014-versioning.md).

| Spec | What it defines |
|---|---|
| [Trajectory schema](trajectory-schema.md) | What a recording contains: runs, episodes, steps, channels |
| [Observers](observers.md) | Seeing what happens: *collect* (env) and *process* (server) |
| [Controller API](controller-api.md) | Changing what happens in the sandbox |
| [Capabilities](capabilities.md) | When a module can be used, and dependencies between modules |
| [Plugin manifest](plugin-manifest.md) | `rlgym_lab.toml`, one format for every plugin |
| [Protocol](protocol.md) | Messages between env, server and UI |
| [State codec](state-codec.md) | Turning a `StateType` into plain data and back |
| [Env config](env-config.md) | Knowing and rebuilding what produced a recording |
| [Data formats by example](data-formats.md) | Every message of one session, in full |

Throughout these pages, msgpack is shown as JSON for readability, and arrays are written as `{"nd": dtype, "shape": [...], "data": <bytes>}`.
