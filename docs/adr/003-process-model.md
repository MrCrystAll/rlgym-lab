# 003. Process model

- **Status:** Decided
- **Date:** 2026-12-19

## Context

Plugins are pip packages, and they must run next to the user's own RLGym code, obs builders and reward functions. The earlier RLGym-Learn-GUI bundled its API with PyInstaller, which isolates it from the user's packages.

## Decision

- The **Tauri app asks the user for a Python interpreter** (an existing venv, or a new one it creates). The picker builds on the RLGym-Learn-GUI venv manager.
- From that interpreter, the app finds everything it needs: the installed core and plugins (through entry points, [007](007-plugin-discovery.md)).
- The app starts the **debugger server in that interpreter, as its own process**. The UI talks to it over HTTP and WebSocket ([005](005-server-ui-api.md)).
- Sandbox envs run in **child processes** started by the server from the user's env factory (see [protocol](../specs/protocol.md)).

## Alternatives considered

- **Bundled Python (PyInstaller sidecar):** pip-installed plugins would not be visible.
- **GUI inside the env process** (the old DearPyGui app): cannot scale to several env processes, remote machines or third-party UI.

## Consequences

The app depends on a working Python install on the user's machine. The interpreter picker must explain clearly what is missing when something is.

## Spike result

Validated by spike (2026-12) on Windows and Linux (in Docker): the app finds the user's interpreters, says what each one lacks, creates a venv, and runs the server in the chosen one, with uv and standard venvs and with spaces and accents in paths. No Python process is left after closing the app, after killing it, or when the server or an env is frozen. This needs a job object on Windows, and a process group plus a "die with the parent" request in each Python process on Linux. From an AppImage, the app must also remove the AppImage's folders from the environment it gives to Python. conda and the Browse dialog on Linux are not tested yet. See [`spikes/4-tauri-python-server`](https://github.com/MrCrystAll/rlgym-lab/blob/master/spikes/4-tauri-python-server/README.md).
