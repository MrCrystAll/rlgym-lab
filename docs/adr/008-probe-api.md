# 008. Probe API (observers and controllers)

- **Status:** Decided
- **Date:** 2026-12-27

## Context

Modules need two things from a running env: **seeing** what happens at each step, and, in the sandbox, **changing** it (a human taking over an agent, setting a state, injecting obs noise…). The earlier `Interceptor` mixed both: every hook was required, actions were changed in place, it never saw the state after a step, and it only wrapped the finished `RLGym`, so engine actions and reward components were invisible.

## Decision

- **The core wraps the user's finished `RLGym`**, including each of its components (state mutator, obs builder, action parser, reward function, conditions, shared info provider, transition engine, renderer). The user changes nothing in how they build their env.
- **A step record is identity (run, episode, t) plus channels.** Every other field, the built-ins included, is a channel that can be turned on or off. See the [trajectory schema](../specs/trajectory-schema.md).
- **Observer:** one class with two optional parts.
    - *collect* runs in the env, receives a step context, and returns a `Collected` (values per agent, and shared ones) that becomes the observer's channel.
    - *process* runs in the server, live and in replay, reads step records and publishes results on topics.
- **Controller:** sandbox only, runs in the env. Before / after hooks on every method call of every wrapped component, plus shortcuts (`on_obs`, `on_engine_actions`, …). Hooks return overrides. Several controllers on the same value are **chained** in the order the user sets. Changing the world is either a jump (`request_set_state`, new linked episode) or a perturbation (`alter_state`, same episode). Everything a controller changes is recorded in `core.control` (original value, final value, who). See the [controller API](../specs/controller-api.md).
- **The built-in `core.*` channels ship as an ordinary plugin** (`rlgym-lab-channels`) written with the public API. If a built-in can't be written with it, the API is missing something.
- **Reward components** use the Void-Logging format (`shared_info["Rewards"]`, flat `"path/to/part" → float`).
- A probe that raises an error is turned off with a warning; the env keeps running.

## Alternatives considered

- **Keep the current Interceptor:** see Context.
- **Analysis inside the env** (env-side observers that compute): can't run in replay, and slows the env.
- **A separate "driver" concept** for agents controlled by a human or a bot: just a controller that overrides one agent's action; a separate concept would bake one use case into the API.
- **Refusing two controllers on the same value:** blocks combinations users want (a human driving + an input-lag controller).

## Consequences

- Replay works for any processor, and old recordings can be re-analysed with new processor code.
- Every enabled channel costs serialization each step; live mode needs sampling.
- *collect* and *process* run in different processes and share only the record. The docs and templates must make that clear.
