# State codec v0

The one piece that knows a specific `StateType`. Everything else (`core.state`, set_state from a recording, the state setter's form, rebuilding obs) only sees the codec's dict. Decided in [ADR 010](../adr/010-state-codec.md).

## Interface

| Method | Used by | Rule |
|---|---|---|
| `id` + `version` | recordings, `env.state_codec` | e.g. `rocket-league/gamestate`, version `1` |
| `encode(state) → dict` | `core.state`, every step | plain values only (numbers, bools, strings, `nd` arrays, nested dicts / lists); must be cheap |
| `decode(dict) → state` | set_state from a recording, replay into a sandbox, obs rebuild | `decode(encode(s))` gives back an equivalent state |
| `schema() → JSON Schema` | the state setter's form, validation, docs | type, unit, range, read-only and group of every field |
| `validate(dict) → errors` | before every `set_state` / `alter_state` | checks the schema can't express (e.g. every agent has a car) |
| `migrate(dict, from_version) → dict` | opening old recordings | optional. Without it, older recordings are view-only (no set_state from them) |

## Example dict (Rocket League, shortened)

Cars are keyed by the agent keys from `hello`, so the state, the channels and `core.control` use the same names.

```json
{
  "tick_count": 1520,
  "goal_scored": false,
  "ball": {
    "position": [0.0, 1200.0, 93.15],
    "linear_velocity": [0.0, -350.0, 0.0],
    "angular_velocity": [0.0, 0.0, 0.0]
  },
  "cars": {
    "blue-0": {
      "team": "blue",
      "physics": {
        "position": [-2048.0, -2560.0, 17.0],
        "linear_velocity": [0.0, 0.0, 0.0],
        "angular_velocity": [0.0, 0.0, 0.0],
        "quaternion": [0.92, 0.0, 0.0, 0.38]
      },
      "boost_amount": 33.3,
      "on_ground": true,
      "demo_respawn_timer": 0.0,
      "ball_touches": 2
    }
  },
  "boost_pad_timers": {"nd": "float32", "shape": [34], "data": "<bytes>"}
}
```

## Schema

Standard JSON Schema, plus optional `x-` hints for the UI:

```json
"position": {
  "type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3,
  "x-unit": "uu", "x-widget": "vector3",
  "x-range": [[-4096, 4096], [-5120, 5120], [0, 2044]],
  "x-group": "Ball"
}
```

Fields the engine computes itself (e.g. `ball_touches`) are `"readOnly": true`: shown, not editable.

**Rotations:** store the exact value (quaternion); the UI widget shows and edits Euler angles. Recommended for every codec.

## How the core uses it

- **Edits are patches.** The UI sends `{"ball": {"position": [0, 0, 500]}}`. The core applies it to `encode(current)` (JSON Merge Patch, arrays replaced whole), then `validate`, `decode`, and `set_state` / `alter_state`. Codecs never handle partial updates.
- **What happened is recorded.** After a set_state, the core encodes the state the engine returned, so the UI can show requested vs. actual.
- **Diffs are generic.** Before / after an alter_state, or between two steps, is a dict diff done by the core.
- **The test kit** checks every codec: round-trip, schema matches `encode`'s output, `encode` speed.

## `codec_from_dataclass`

For custom envs whose state is a dataclass: builds `encode` / `decode` / `schema` from the type hints. **UI hints are optional.** Without them the form still works from the types alone (numbers, vectors, bools); hints (units, ranges, groups) only improve it and can be added later, e.g. with `typing.Annotated`.
