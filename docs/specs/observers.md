# Observers v0

How a module sees what happens in an env. Decided in [ADR 008](../adr/008-probe-api.md). For changing what happens, see the [controller API](controller-api.md).

## One class, two optional parts

| Part | Runs in | Receives | Produces |
|---|---|---|---|
| *collect* | the env process | a **step context** | a plain dict `{agents, global}`, which becomes the observer's channel |
| *process* | the server, live **and** in replay | each step record | results published on topics |

Most observers only need *process*: they read built-in channels such as `core.reward_components`, write no env code, and work in replay automatically.

Hooks, all no-op by default: run start, episode start, episode end, close.

**The two parts run in different processes and share only the step record.** Whatever *collect* stores on `self` is not visible to *process*, and the reverse.

## The step context (given to *collect*)

agents + their RLGym ids · the state + the env's codec · obs · policy actions · engine actions · rewards · terminated / truncated · shared_info · control (what controllers changed).

Agents are named by their text keys everywhere in the context, except in `shared_info`: the env fills it, so it uses RLGym's own ids, which may not be text. `agent_ids` gives the RLGym id of each agent, e.g. to read `shared_info["Rewards"]`.

The built-in `core.*` channels are written using only this context. If one of them can't be, the API is missing something.

## Rules for *collect*

- Return **plain values only**: numbers, bools, strings, numpy arrays, nested dicts / lists of those. Anything complex goes through a codec.
- Per-agent values go under `agents`, keyed by the agent keys from `hello`; the rest under `global`.
- The format is inferred from the values and announced (`channels` event), unless the observer [gives it](#formats). A later change of **type** logs a warning; a change of size doesn't, since some envs do it normally (e.g. obs that grow with the number of players).
- Keep it cheap: it runs every step, in the env. Small computations (a touch flag) are fine; aggregation belongs in *process*.

## Formats

| Format | Values |
|---|---|
| `bool`, `int64`, `float64`, `str` | one value |
| `nd:float32[92]` | an array, with its type and shape |
| `list<float64>` | a list |
| a dict of formats | a dict whose keys stay the same |
| `null` | only null so far |
| `map<str,float64>`, `codec:<id>@<version>`, `any` | a dict whose keys change, a state, anything. Values can't show these, so the observer gives them |

- An observer gives its format with the optional `formats` method, called once, after its first values. It returns `{agents, global}`, with one format for all agents. The lab then doesn't look for type changes in that channel.
- **A format is announced again when it gets more precise.** At `t = 0`, actions and rewards are still `null`, so theirs comes with the first real step. Integers that become floats also count as more precise, not as a change of type.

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
