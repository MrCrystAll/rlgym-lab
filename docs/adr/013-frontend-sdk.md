# 013. Frontend SDK

- **Status:** Decided
- **Date:** 2026-12-20

## Context

Every module UI needs to talk to the core: subscribe to topics, send commands, read recordings, follow the app's theme. Without a shared library, each module writes its own WebSocket code and breaks when the server API changes.

## Decision

- **`@rlgym-lab/sdk`**, an npm package that every module UI uses.
- Its REST client is **generated from FastAPI's OpenAPI spec**, as RLGym-Learn-GUI did. WebSocket message types are exported as JSON Schema and turned into TypeScript types.
- It provides: streams (RxJS), commands, a **shared selection** (current run / episode / step) so modules follow each other, the theme, shared widgets (step timeline, agent picker), and loading other modules' UI pieces **by capability name** (`ui.*`).

## Alternatives considered

- **Modules call the server directly:** duplicated code, breaks on API changes.
- **A hand-written client:** drifts from the server.

## Consequences

The SDK has its own semver version line; module manifests declare the SDK range they support.
