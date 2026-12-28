# 012. Policy formats and export

- **Status:** Decided
- **Date:** 2026-12-19

## Context

Playing against a bot, analysing what a policy would do, and exporting a bot to RLBot all need to load a checkpoint and call it. Checkpoint formats depend on the algorithm (RLGym-Learn's PPO is one of many), and users will define their own.

## Decision

- A **policy format** is a plugin kind. It provides a **loader** (checkpoint → a policy that maps obs to actions) and its own **exporters**, which follow the export API.
- PPO from rlgym-learn-algos is the first example format, not a built-in.
- The first export target is **RLBot v5** (`rlbot>=2` on PyPI).

## Alternatives considered

- **Built-in PPO only:** excludes every other algorithm and user-defined format.

## Consequences

Each installed format provides a `policy.<format>` capability ([009](009-capability-model.md)). The RLGym-Learn checkpoint layout becomes the PPO loader's test fixture.
