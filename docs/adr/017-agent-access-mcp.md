# 017. Agent access (MCP)

- **Status:** Parked
- **Date:** 2026-12-19

## Context

Agents such as Claude Code should be able to use rlgym-lab: read recordings, inspect reward breakdowns, drive a sandbox.

## Proposed decision (parked)

- **One MCP server inside the debugger server**, not one per module.
- Each module adds tools and resources through its manifest (`[mcp]`, reserved in v0), named by module (`state_setter.set_state`). Recordings can be MCP resources.
- **Read-only tools by default.** Tools that change things (set_state, stepping, export) need the user to turn them on, the same rule as controllers.

## Alternatives considered

- **One MCP server per module, aggregated by the app:** proxying between processes and ports for no real gain; harder setup.

## Why parked

Not needed for the first phases. The `[mcp]` manifest section is reserved so it can be added without breaking plugins.
