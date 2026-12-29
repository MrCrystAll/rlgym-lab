# Roadmap

Phases in order; no dates yet. Every phase ships docs for what it adds, a changelog per package, PyPI releases through trusted publishing and app installers on GitHub Releases.

## 0. Foundations (now)

Decisions and specs, no feature code.

- [x] ADRs 001 to 016, 018 and 019 decided; 017 parked ([ADRs](adr/README.md))
- [x] Specs drafted ([specs](specs/README.md))
- [x] Spikes, small throwaway tests of the riskiest assumptions:
    - [x] Native Federation: a module UI loaded at runtime from an installed wheel, in the Tauri webview
    - [x] Discovery: reading `rlgym_lab.toml` through the entry point without importing the package
    - [x] Step size and speed: a Rocket League step with all `core.*` channels over ZMQ + msgpack, on Windows
    - [x] Tauri: starting the server in a user-picked interpreter; self-update from GitHub Releases
- [x] Monorepo skeleton (uv + pnpm workspaces, Tauri app), dev container
- [x] CI on Windows + Linux × Python 3.10–3.13
- [ ] Docs site (Zensical) and landing site
- [x] `rlgym-lab` 0.0.1 on PyPI to claim the name
- [ ] Void-Logging's `api/` published on its own (depends only on rlgym)
- [x] README, CONTRIBUTING, license, code of conduct
- [ ] Clean up the earlier Debugger code: fix `MultiAgentComponent` agent matching and `MultiAgentsActionParser` action mapping; retire the DearPyGui app; mark `rlgym-debugger` 0.x as superseded

**Done when:** every ADR is decided, the specs are on the docs site, CI is green on the skeleton, and `rlgym-lab` 0.0.1 is on PyPI.

## 1. Core + sandbox

Core runtime, capability model, control plane; the built-in channels as a plugin (proves the API); Cartpole adapter; Tauri + Angular shell; state setter (saved as a `StateMutator`).

*Done when:* you can set a Cartpole state in the UI and see it in the renderer.

## 2. Replay

Recorder and trajectory files; step-by-step analyzer; reward components in the Void-Logging format.

*Done when:* you can record an episode and scrub it step by step.

## 3. Rocket League + policies

Rocket League adapter (`GameState` codec); policy-format plugin type, PPO as the first example; human player against an agent.

*Done when:* you can play against your bot in the sandbox.

## 4. Export

Export API, with each policy format bringing its own exporters; RLBot v5 target (`rlbot>=2`).

*Done when:* a checkpoint becomes a runnable RLBot v5 bot.

## 5. Live + ecosystem → 1.0

RLGym-Learn bridge with sampling; remote attach; module template and compatibility test kit; frozen schema v1 and a semver'd SDK.
