# Observers v0

How a module sees what happens in an env. Decided in [ADR 008](../adr/008-probe-api.md). For changing what happens, see the [controller API](controller-api.md).

## One class, two optional parts

| Part | Runs in | Receives | Produces |
|---|---|---|---|
| *collect* | the env process | a **step context** | a `Collected` with plain values, which becomes the observer's channel |
| *process* | the server, live **and** in replay | each step record | results published on topics |

Most observers only need *process*: they read built-in channels such as `core.reward_components`, write no env code, and work in replay automatically.

Hooks, all no-op by default: run start, episode start, episode end, close.

**The two parts run in different processes and share only the step record.** Whatever *collect* stores on `self` is not visible to *process*, and the reverse.

## The step context (given to *collect*)

agents + their RLGym ids · the state + the env's codec · obs · policy actions · engine actions · rewards · terminated / truncated · shared_info · control (what controllers changed).

Agents are named by their text keys everywhere in the context, except in `shared_info`: the env fills it, so it uses RLGym's own ids, which may not be text. `agent_ids` gives the RLGym id of each agent, e.g. to read `shared_info["Rewards"]`.

The built-in `core.*` channels are written using only this context. If one of them can't be, the API is missing something.

### Names of the agents

For RLGym, an agent's id can be any hashable object, but messages and recordings need text:

- **The id's own text** is its name: `blue-0`, `3`, `('blue', 0)`.
- **An id without a usable text gets a number**: `agent-0`, `agent-1`, in the order the agents are first seen. This is the case of an object without a `__str__`, even inside a tuple, since Python's text for it changes at every run.
- Two agents never share a name: the second one gets a suffix, such as `1-2`.
- The env always gets its own ids back.
- Like RLGym, the lab recognizes an agent by `==` and `hash`. New ids that aren't equal to the previous ones are new agents, with new names.

## Rules for *collect*

- Return **plain values only**: numbers, bools, strings, numpy arrays, nested dicts / lists of those. Anything complex goes through a codec.
- Return a `Collected`. Per-agent values go in `agents`, keyed by the agent keys from `hello`; the rest in `shared`. It is recorded as `{agents, global}`: `global` can't be a field name in Python. Return `None` to record nothing at a step.
- The [format](#formats) comes from the return type or the values, and is announced (`channels` event). A later change of **type** logs a warning; a change of size doesn't, since some envs do it normally (e.g. obs that grow with the number of players).
- Keep it cheap: it runs every step, in the env. Small computations (a touch flag) are fine; aggregation belongs in *process*.

## Formats

The return type of *collect* tells the format. It is optional: without it, the lab finds the format from the values.

```python
class Touch(TypedDict):
    touched: bool
    hit_force: float


class TouchTracker(Observer):
    def collect(self, step: StepContext) -> Collected[Touch, None]: ...
```

`Collected[Touch, None]` records a `Touch` for each agent, and nothing shared.

| Format | Values | Type |
|---|---|---|
| `bool`, `int64`, `float64`, `str` | one value | `bool`, `int`, `float`, `str` |
| `list<float64>` | a list | `list[float]` |
| a dict of formats | a dict whose keys stay the same | a `TypedDict` |
| `map<str,float64>` | a dict whose keys may change | `dict[str, float]` |
| `codec:<id>@<version>` | a state | `EncodedState` |
| `nd:float32[92]` | an array, with its type and shape | found from the values |
| `any` | values with nothing in common | `int \| str` |
| `null` | only null so far | |

- **`Any` means "look at the values"**. The lab warns if those change type.
- Values can't show that keys may change, nor which codec made a state. Only the return type can.
- The lab doesn't check the values against the observer's type, to keep *collect* cheap. A type checker does.
- A type that can't be read when the env runs (e.g. imported under `if TYPE_CHECKING:`) logs a warning, and the values are used.
- **All agents share one format.** If they only differ in size, the first size seen is announced; if they differ in type, `any`. The values themselves are always exact.
- **A format is announced again when it gets more precise, or was wrong.** At `t = 0`, actions and rewards are still `null`, so if their types tell nothing, their format comes with the first real step. Integers that become floats also count as more precise, not as a change of type.

### Values whose type depends on the env

An observer can't know the types of the env's obs, actions and rewards. It uses these names instead, e.g. `Collected[EnvReward, None]`, and the lab reads the type that the env declares:

| Name | Read from |
|---|---|
| `EnvObs` | the obs builder: what `build_obs` returns |
| `EnvAction` | the action parser: the actions `parse_actions` receives |
| `EnvEngineAction` | the action parser: what `parse_actions` returns |
| `EnvReward` | the reward function: what `get_rewards` returns |

- **The method's types come first**, e.g. `-> dict[str, float]`, then those of its class, e.g. `RewardFunction[str, MyState, float]`. The user changes nothing in their env.
- **The values win over the env's types.** They are compared at each step. If they don't match, the lab warns once and announces the format of the values.
- Types that tell nothing are ignored without a warning, and the values are used: no type, `Any`, a numpy array (its shape is missing) or a custom class.

## Rules for every observer

- A probe that raises an error is turned off with a warning; the env keeps running.
- Observers never change anything. To raise a problem, publish an `alert`; the UI or a controller the user enabled decides what to do.

## Replay

To show a recorded episode, the server feeds its recorded step records through the same *process* code. A UI panel can't tell live from replay. Old recordings can be re-analysed with new *process* code without running the env again.

## Limits

- *process* sees only what is in the step record.
- No backfilling: a collector added today can't fill old recordings (except, later, by replaying recorded states through a sandbox).
- Every enabled channel adds to every step's message and to the recording.

## Example: a touch tracker

See [Data formats by example](data-formats.md) for every message it produces.
