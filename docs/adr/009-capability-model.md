# 009. Capability model

- **Status:** Decided
- **Date:** 2026-12-27

## Context

A module only makes sense in some situations: the human player needs a sandbox with more than one agent, the step analyzer needs a recording with states. Modules also build on each other (a module reusing another's processed results or UI piece). Without a shared mechanism, each module writes its own checks and error messages.

## Decision

- **Capabilities are dotted names** grouped by provider: `env.*`, `mode.*`, `channel.*`, `topic.*`, `ui.*`, `input.*`, `policy.*`. A capability can carry a version (`ui.state-setter/editor@1`).
- **Modules declare** in their manifest: `requires`, `any_of` (one per group), `optional`, and `[provides]` (topics and UI pieces). Channels are provided automatically by observers.
- **Checked twice:** at discovery (core range, required plugins, cycles) and on every context change (opening an env or a recording, switching mode). Modules with unmet needs are greyed out **with the reason**.
- **Module dependencies are in v0**, through `topic.*` and `ui.*`. pip installs the code; the manifest says what must be available. Providers' processors run first. Calling another module's backend directly is not in v0.

See the [capabilities spec](../specs/capabilities.md).

## Alternatives considered

- **Checks inside each module:** duplicated logic and inconsistent messages.
- **Dependencies later:** the built-in channels are already a plugin other modules depend on, so dependencies exist from day one.

## Consequences

The capability names become part of the public API and are versioned with the core.
