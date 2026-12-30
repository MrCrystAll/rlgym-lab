# 010. State codec

- **Status:** Decided
- **Date:** 2026-12-20

## Context

`StateType` is different for every env (Rocket League's `GameState` is full of numpy arrays and nested objects). Recordings, the state setter, set_state from a recording and rebuilding obs all need states in a form they can store, show, edit and turn back into a real state.

## Decision

- **Each env has a codec**, written by the env maintainer, or by the user for a custom state.
- A codec provides: `id` + `version`, a **pydantic `model`** of the state, `encode(state) → model`, `decode(model) → state`, and optionally `migrate(dict, from_version)`. From the model, the core gets the plain values to record, the validation and the JSON Schema (with optional `x-` UI hints).
- A **`codec_from_dataclass`** helper uses a dataclass as its own model. UI hints are optional.
- Rotations are stored exactly (quaternion); the UI shows and edits Euler angles.

See the [state codec spec](../specs/state-codec.md).

## Alternatives considered

- **pickle:** opaque, unsafe to load, breaks between versions.
- **Our own conversion from type hints, with `schema()` and `validate()` written in each codec:** the first version of this decision. It was built, then replaced on 2026-12-30: pydantic does the same, is widely used, and was already needed by FastAPI.
- **Generic introspection of any object:** guesses, and fails silently on real states.

## Consequences

An env without a codec works, but without `env.state_codec`: no state setter, no `core.state` channel.

The core needs pydantic 2.12 or newer in the user's interpreter.
