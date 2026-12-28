# 007. Plugin discovery

- **Status:** Decided
- **Date:** 2026-12-20

## Context

The app has to list installed plugins quickly and safely, without running their code. Importing 20 plugins could mean importing torch 20 times.

## Decision

- Each plugin registers under the **`rlgym_lab.plugins` entry point** in its `pyproject.toml`.
- Each plugin ships a **`rlgym_lab.toml` manifest** at its package root: pure data, no code.
- The core reads the manifest through `importlib.metadata`, **without importing the package**. Backend, observers, controllers and UI are loaded only once the plugin is enabled.
- One manifest format for every kind of plugin (module, env adapter, policy format). See the [plugin manifest spec](../specs/plugin-manifest.md).
- A spike confirms the "read without importing" part before this is relied on.

## Alternatives considered

- **A config file listing installed modules:** duplicates what pip already knows, and drifts.
- **A Python manifest object behind the entry point:** more flexible, but runs code on discovery.

## Consequences

Version, authors and license come from pip metadata, so they are never written twice.

## Spike result

Validated by spike (2026-12): manifests were read without importing any plugin, for normal and editable installs, on Windows with Python 3.12 and 3.15, and on Linux with Python 3.10 to 3.15. One precision: `importlib.metadata` lists the plugins, but its file list does not contain the manifest for editable installs, so the package folder is located through Python's import finders (which does not run the package). See [`spikes/1-discovery`](https://github.com/MrCrystAll/rlgym-lab/blob/master/spikes/1-discovery/README.md).
