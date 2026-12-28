# 002. Repo layout

- **Status:** Decided
- **Date:** 2026-12-19

## Context

rlgym-lab has a Python core, official plugins, an npm SDK, an Angular shell and a Tauri app. They change together during early development, and contributors need one place to build and test everything. Development happens on Windows, which makes some Python and Linux tooling harder to use.

## Decision

- **One monorepo** holding:
    - a **uv workspace** for every Python package (core, built-in channels, env adapters, official plugins);
    - a **pnpm workspace** for the frontend (SDK, Angular shell, official module UIs);
    - the **Tauri app**.
- A **dev container** (`Dockerfile`, `docker-compose.yml`, `.devcontainer/`) gives every contributor the same Linux environment.
- Python tooling: ruff, pyright, pytest. Frontend: ESLint, Prettier.

## Alternatives considered

- **One repo per package:** each package versions and releases on its own, but every cross-package change needs several coordinated pull requests.

## Consequences

CI builds and tests the whole repo on every change. Packages still keep their own versions ([014](014-versioning.md)).
