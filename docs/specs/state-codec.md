# State codec v0

The one piece that knows a specific `StateType`. Everything else (`core.state`, set_state from a recording, the state setter's form, rebuilding obs) only sees the codec's dict. Decided in [ADR 010](../adr/010-state-codec.md).

## Interface

A codec goes through a **[pydantic](https://docs.pydantic.dev) model** of the state: a `BaseModel`, or a dataclass pydantic can read.

```
state ──encode──▶ model ──core──▶ dict (messages, recordings, UI)
state ◀──decode── model ◀──core── dict
```

What the author of a codec writes:

| Part | Used by | Rule |
|---|---|---|
| `id` + `version` | recordings, `env.state_codec` | e.g. `rocket-league/gamestate`, version `1` |
| `model` | everything below | its fields say what a state contains, its validators which states are valid (e.g. every agent has a car) |
| `encode(state) → model` | `core.state`, every step | must be cheap |
| `decode(model) → state` | set_state from a recording, replay into a sandbox, obs rebuild | `decode(encode(s))` gives back an equivalent state |
| `migrate(dict, from_version) → dict` | opening old recordings | optional. Without it, older recordings are view-only (no set_state from them) |

What the core does with it:

| Method | Result |
|---|---|
| `dump(state) → dict` | plain values only: numbers, bools, strings, nested dicts / lists. It shares nothing with the state, because many engines change the same object at every step |
| `load(dict) → state` | checks the dict first, before every `set_state` / `alter_state`. An unknown field is an error, so a misspelled one is never ignored. Otherwise the model decides what is valid: `strict=True` in its config also refuses text where a number is expected. Every problem is reported, with the name of its field |
| `schema() → JSON Schema` | type, unit, range, read-only and group of every field, for the state setter's form and the docs |

**Arrays in a state are lists.** `decode` turns them back into arrays. State vectors are short, so this costs nothing. Obs and actions don't go through the codec and stay arrays.

```python
class LanderModel(BaseModel):
    angle: float = Field(json_schema_extra={"x-unit": "rad"})
    position: tuple[float, float]


class LanderCodec(StateCodec[LanderState, LanderModel]):
    id = "lunar-lander/state"
    version = 1
    model = LanderModel

    def encode(self, state): ...
    def decode(self, model): ...
```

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
  "boost_pad_timers": [0.0, 0.0, 3.2, 0.0]
}
```

## Schema

Standard JSON Schema, made by pydantic from the model, plus optional `x-` hints for the UI, given with `Field(json_schema_extra={…})`:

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

- **Edits are patches.** The UI sends `{"ball": {"position": [0, 0, 500]}}`. The core applies it to `dump(current)` (JSON Merge Patch, arrays replaced whole), then `load`, and `set_state` / `alter_state`. Codecs never handle partial updates.
- **What happened is recorded.** After a set_state, the core encodes the state the engine returned, so the UI can show requested vs. actual.
- **Diffs are generic.** Before / after an alter_state, or between two steps, is a dict diff done by the core.
- **The test kit** checks every codec: round-trip, schema matches `dump`'s output, `dump` speed.

## `codec_from_dataclass`

For custom envs whose state is a dataclass: the dataclass is its own model, so there is nothing to write.

```python
codec_from_dataclass(CartPoleState, "cartpole/state")
```

The UI's form works from the types alone (numbers, vectors, bools). Hints (units, ranges, groups) only improve it and can be added later, with `typing.Annotated` and pydantic's `Field`.

Write a codec with its own model when the dataclass:

- holds live objects such as a physics world, or numpy numbers other than `float64`
- holds numpy arrays, unless their type hints say how to read and write them (below)
- has fields its `__init__` doesn't take (`init=False`): they can be recorded, but `load` refuses them
- belongs to another package and needs hints or validators

## Numpy values

In a model, convert them before pydantic reads them:

```python
def to_python(value):
    return value.tolist() if isinstance(value, (np.ndarray, np.generic)) else value


Vector = Annotated[tuple[float, float, float], BeforeValidator(to_python)]
```

In a dataclass that keeps its arrays, the type hint says how to read and write them:

```python
Grid = Annotated[
    np.ndarray,
    PlainValidator(lambda value: np.array(value, np.float32), json_schema_input_type=list[list[float]]),
    PlainSerializer(to_python, return_type=list[list[float]]),
]
```

`float32` values come back identical, because a Python float holds each of them exactly.
