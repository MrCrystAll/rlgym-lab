# Trajectory schema v0

What a recording contains. The schema has its own version line ([ADR 014](../adr/014-versioning.md)).

## Structure

```
Run ── 1 : many ── Episode ── 1 : many ── Step ── 1 : many ── Channel
```

### Run (`run.json`)

- `run_id`, `schema_version`
- `created_at`, `mode`: `sandbox` / `replay` / `live`
- **channels recorded:** names and formats, from the `channels` announcements. A converted value's format names its converter and version
- env adapter name + version, `rlgym-api` version
- **env:** factory, components, `config` dicts, code version. See [Env config](env-config.md)
- agents (id ↔ string key), obs and action spaces
- **policy** (all optional): format, checkpoint path, hash; where it was trained (training project / run / session)
- tags, notes

### Episode

Episode facts come from the core's lifecycle (it sees every `reset()` and `set_state`), not from step fields.

- `episode_id`, index in the run
- **started by:** `reset` or `set_state`
- **continues from:** previous episode + step, when started by a set_state
- agents at reset; the initial state is `core.state` at `t = 0`
- length, **end reason:** `terminated` / `truncated` / `set_state` / `stopped`
- start and end wall time
- **returns per agent (optional):** added by the returns processor, only when `core.rewards` is announced as a number per agent. Nothing may rely on them being there

### Step

- **Identity only:** `run`, `episode`, `t`, wall time.
- Everything else is a **channel**: `{name: {"agents": {...}, "global": {...}}}`. A channel is recorded only while its collector is on.
- `t = 0` is a real step: it carries the initial state and obs, with no actions or rewards.
- A field that doesn't apply is `null`, never left out.

## Built-in channels

They ship as the `rlgym-lab-channels` plugin and are written with the public [observer API](observers.md). Each can be turned on or off, except where noted.

| Channel | Content |
|---|---|
| `core.state` | the state through the env's [codec](state-codec.md), every step while on |
| `core.obs` | the obs built from this step's state, which each agent acts on next |
| `core.actions` | policy action + engine action per agent |
| `core.rewards` | reward per agent, in whatever format the env uses (a number, an array, a dict…). The core records it and never computes with it |
| `core.done` | `terminated` / `truncated` per agent |
| `core.reward_components` | reward breakdown, Void-Logging format (from `shared_info["Rewards"]`) |
| `core.shared_info` | all of shared_info; values that can't be saved are skipped with a warning |
| `core.control` | what controllers changed (original, final, who). Present at the steps where something was changed, and always on. An `alter_state` is recorded in the step after it, even without a controller |

Plugin channels are named after the plugin id. The `core.` prefix is reserved for `rlgym-lab-channels`, whose observers each give their id to one channel.

Turning off `core.state` also removes set_state from a recorded step and obs rebuilding; the app says so when the user turns it off.

## State-only recordings

A recording with `core.obs` turned off. Obs are rebuilt on demand from `core.state`, with the original obs builder (rebuilt through [Env config](env-config.md)) or a different one, to compare obs builders on the same states.

## Events

`pause`, `resume`, `marker`, `alert` (from observers). A **set_state** (jump) ends the episode and starts a linked one. An **alter_state** (perturbation) keeps the episode; the state before and after is in `core.control`.

## On disk

One folder per run:

```
run_<id>/run.json
run_<id>/episodes/<n>/chunk_0000.msgpack    written while capturing
run_<id>/compacted/<channel>.parquet        after compaction, one table per channel
```

Arrays are stored as dtype + shape + bytes. The state goes through its codec. Any other value that isn't plain (e.g. an obs, action or reward that is a user's own class) goes through its [converter](../adr/018-value-converters.md). Without one, it is stored as `null`, with one warning per channel. **Readers ignore channels and fields they don't know**, so every v0.x recording keeps opening.
