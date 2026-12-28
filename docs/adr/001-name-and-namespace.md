# 001. Name and namespace

- **Status:** Decided
- **Date:** 2026-12-19

## Context

The earlier iterations were published as `rlgym-debugger`. The project now covers far more than debugging: sandbox tools, replay, analysis, export. The name shows up in package names and imports, so it has to be settled before anything is released.

## Decision

- The project is **rlgym-lab**. The core distribution on PyPI is `rlgym-lab`.
- All Python code lives under the `rlgym_lab` namespace (`rlgym_lab.core`, `rlgym_lab.channels`, …). Plugins are separate distributions named `rlgym-lab-<name>`.
- `rlgym-lab` 0.0.1 is published early to claim the name: a minimal package with a README pointing to these docs.

## Alternatives considered

- **Keep `rlgym-debugger`:** undersells the project.
- **`rlgym-assistant`:** "assistant" now reads as an AI chatbot.

## Consequences

The old `rlgym-debugger` 0.x packages are marked as superseded and are not developed further.
