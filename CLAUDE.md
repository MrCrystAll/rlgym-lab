# rlgym-lab

A Tauri + Angular desktop app for understanding RLGym agents, built from pip-installable plugins. The Python server runs in the user's own interpreter. Sandbox and replay tools come first; live attach to RLGym-Learn training comes last. Built for the RLGym community.

## Read first

- `docs/index.md`: what the project is
- `docs/roadmap.md`: phases and the Phase 0 checklist
- `docs/adr/`: every architecture decision (001 to 016, 018 and 019 Decided, 017 Parked)
- `docs/specs/`: the v0 contracts (trajectory schema, observers, controller API, capabilities, plugin manifest, protocol, state codec, env config, data formats)

The specs are the source of truth for formats and APIs. If code and a spec disagree, ask before changing either.

## Current state

**Phase 0 (Foundations).** Design work is done, and so are the four **spikes**, small throwaway experiments that tested the assumptions the ADRs rest on. Every tested decision holds. Read a spike's README before building the real version: its findings list the traps.

1. **Discovery without importing** (ADR 007): done, Windows and Linux.
2. **Step size and speed over ZMQ** (ADRs 004, 011): done, Windows and Linux.
3. **Native Federation from an installed wheel** (ADR 006): done, Windows and Linux.
4. **Tauri and the Python server** (ADRs 003, 016): done, Windows and Linux. The real app also updated itself from 0.0.1 to 0.0.2 on GitHub Releases. Once it runs a Python server, that server must be stopped in the updater's `on_before_exit` hook.

`spikes/linux/` has the Docker image that runs them on Linux.

The **monorepo skeleton** is in place: `packages/` (Python), `frontend/` (SDK and Angular shell), `desktop/` (Tauri), and the dev container. `README.md` has the layout and commands.

**Phase 1** has started: plugin discovery is in `packages/core` (`discovery.py`, `manifest.py`, `capabilities.py`), and so are the state codecs (`codec.py`), the observers (`observer.py`), the wrapper around the user's env (`lab_env.py`), the messages and sockets between an env process and the server (`messages.py`, `hello.py`, `connection.py`), and the env process itself (`env_process.py`), which the server starts with `env_launcher.py`. It handles `ping`, `reset`, `step`, `pause`, `resume`, `set_state` and `alter_state`; the other commands are not written yet. Controllers change what passes between the env's components (`controller.py` is their API, `control.py` runs them); what they do between steps (`ctx.pause()`, `request_set_state`…) and `on_engine_config` are not written yet. The built-in `core.*` channels are in `packages/channels`. `packages/cartpole` is the CartPole adapter (`rlgym-lab-cartpole`), for the maintainer's `rlgym-cartpole`.

**CI** (`.github/workflows/ci.yml`) runs every check on Windows and Linux, and opens the packaged app (`desktop/check-app.mjs`). `release-python.yml` publishes one Python package to PyPI; only the maintainer starts it. `release-app.yml` publishes the desktop app on GitHub Releases, also started by hand; installed apps then offer the update (`desktop/src/updates.rs`, `update-bar.ts`). `rlgym-lab` 0.0.1 is published, to hold the name. The license is GPL-3.0-or-later.

The **docs site** is built from `docs/` with Zensical (`zensical.toml`, `pnpm dev:docs`) and published by `docs.yml`. New pages must be added to its `nav`, and nested lists need 4 spaces.

`CONTRIBUTING.md` has the checks to run and the docs rules.

Next: landing site and the older projects (see the roadmap), then Phase 1.

## Rules

- **Spike code lives in `spikes/<n>-<name>/`** and is never imported by real packages. Each spike gets a `README.md` with how to run it and its results.
- **Results go back into the ADR** as a short note at the end: `Validated by spike (YYYY-MM): …`, or a clear description of what failed and the proposed fallback.
- **Don't change a Decided ADR or a spec without asking.** If a spike shows a decision doesn't hold, stop and explain, with the fallback the ADR lists.
- Don't commit or push unless asked.

## Conventions

- Development happens on **Windows**; also support Linux. No macOS for now. Python >= 3.10.
- Python: uv workspace, ruff, pyright, pytest. Sphinx-style docstrings (`:param:`, `:type:`, `:return:`).
- Frontend: Angular (Native Federation), pnpm, ESLint, Prettier. The maintainer knows Angular well and Tauri less, so explain Tauri / Rust specifics when they come up.
- Names: the core distribution is `rlgym-lab`; plugins are `rlgym-lab-<name>`; the built-in channels are `rlgym-lab-channels`; Python namespace `rlgym_lab.*`. Plugin ids may not start with `core.`.

## Related projects of the maintainer

- `D:\PyCharmProjects\Debugger`: the earlier `rlgym-debugger` (Interceptor, human player, multi-agent helpers). Superseded; has known bugs in `MultiAgentComponent` and `MultiAgentsActionParser`.
- `D:\PyCharmProjects\RLGym-Learn-GUI`: earlier Electron + FastAPI GUI for RLGym-Learn. Reuse ideas: the venv manager (interpreter picker), the OpenAPI-generated TypeScript client, the checkpoint layout (PPO loader fixture). Ignore `RLGym-Learn-GUI-v2`.
- `D:\PyCharmProjects\Void_Projects_Tests`: test projects produced by RLGym-Learn-GUI, including real PPO checkpoints.
- https://github.com/cryystall-void-python/Void-Logging: the reward-components format (`shared_info["Rewards"]`) the schema adopts. Its `api/` depends only on rlgym.
