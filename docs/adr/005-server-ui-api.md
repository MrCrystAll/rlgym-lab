# 005. Server ↔ UI API

- **Status:** Decided
- **Date:** 2026-12-20

## Context

The UI needs queries (plugins, runs, episodes, recorded steps), commands (start a sandbox, pause, set_state) and live streams (processor outputs).

## Decision

- **FastAPI** in the debugger server.
- **REST** for queries and commands. Each module's backend adds its routes under `/plugins/{id}/…`.
- **WebSocket** (`/ws`) for streams: the UI subscribes to topics, optionally with a rate limit.
- The OpenAPI spec FastAPI produces is the source for the generated TypeScript client ([013](013-frontend-sdk.md)).

## Alternatives considered

- **Tauri IPC only:** ties the UI to the desktop app and rules out a browser fallback or remote servers.
- **gRPC-web:** more tooling, no benefit for this API.

## Consequences

The same API serves the Tauri app, a browser, and later remote servers.
