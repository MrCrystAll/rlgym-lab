# 010. State codec

- **Status:** Decided
- **Date:** 2026-12-20

## Context

`StateType` is different for every env (Rocket League's `GameState` is full of numpy arrays and nested objects). Recordings, the state setter, set_state from a recording and rebuilding obs all need states in a form they can store, show, edit and turn back into a real state.

## Decision

- **Each env has a codec**, written by the env maintainer, or by the user for a custom state.
- A codec provides: `id` + `version`, `encode(state) → dict` (plain values only), `decode(dict) → state`, `schema()` (JSON Schema with optional `x-` UI hints), `validate(dict) → errors`, and optionally `migrate(dict, from_version)`.
- A **`codec_from_dataclass`** helper builds a codec from a dataclass's type hints. UI hints are optional.
- Rotations are stored exactly (quaternion); the UI shows and edits Euler angles.

See the [state codec spec](../specs/state-codec.md).

## Alternatives considered

- **pickle:** opaque, unsafe to load, breaks between versions.
- **Generic introspection of any object:** guesses, and fails silently on real states.

## Consequences

An env without a codec works, but without `env.state_codec`: no state setter, no `core.state` channel.
