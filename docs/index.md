# rlgym-lab

A desktop app for understanding RLGym agents, built from pip-installable plugins.

Training a reinforcement learning agent is a fairly blind effort: there is little standard for what to log, and results show only after long training. rlgym-lab aims to make an agent's environment and behaviour as transparent as possible, with tools anyone can extend.

## What it is

- A **Tauri + Angular** app. The **Python server runs in your own interpreter**, so plugins sit next to your RLGym code.
- **Plugins** (pip packages) add tools: a Python backend, observers, controllers, and an Angular UI.
- **Three modes:** sandbox (the app runs your env), replay (recordings), and later live (attached to RLGym-Learn training).
- Your RLGym's own renderer stays outside the app.

## Planned tools

- **State setter:** set a state for the agent and see it in the env's renderer.
- **Human player:** play in the env alongside or against the agent.
- **Step-by-step analyzer:** reward breakdown, state and action analysis, step by step.
- **Exporter:** turn a checkpoint into a bot for another API, starting with RLBot v5.

## Where to read next

- [Roadmap](roadmap.md)
- [Architecture decisions](adr/README.md)
- [Specs](specs/README.md)
- [Python API](reference/python.md)
- [How to contribute](https://github.com/MrCrystAll/rlgym-lab/blob/master/CONTRIBUTING.md)
