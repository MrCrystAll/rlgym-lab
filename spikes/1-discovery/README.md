# Spike 1: discovery without importing

Tests [ADR 007](../../docs/adr/007-plugin-discovery.md): can the core read each plugin's `rlgym_lab.toml` through the `rlgym_lab.plugins` entry point without importing the plugin?

**Result (Windows 10, Python 3.12 and 3.15, 2026-12-27; Linux, Python 3.10 to 3.15, 2026-12-28): yes**, for normal and editable installs. The manifest has to be located with Python's import finders: the file list in `importlib.metadata` is not enough for editable installs.

## Run

Needs `uv`. Downloads build backends from PyPI; takes under two minutes.

```powershell
python spikes/1-discovery/run_spike.py --python 3.12 --python 3.15
```

On Linux, see [`spikes/linux`](../linux/README.md).

- `--only <text>` runs only the matching configurations, without the timing (e.g. `--only 3.12-uv`).
- `--work <folder>` changes where plugins and venvs go. The default is the system temp folder.

## What it does

`run_spike.py` generates dummy plugins whose `__init__.py` raises an error, installs them, and runs `discover.py` in that environment. It also imports each plugin on purpose, to confirm the error really fires. All paths contain spaces.

Covered: hatchling, uv_build and setuptools; `src` and flat layouts; plain packages and packages inside the `rlgym_lab` namespace; uv and pip; setuptools' default, strict and compat editable modes.

`discover.py` compares two ways to find the manifest:

| Strategy | Normal install | Editable install |
|---|---|---|
| **A.** Look it up in the distribution's file list (`importlib.metadata` `files`) | found | **never found** |
| **B.** Ask the import finders where the package is, then read the file there | found | found |

No plugin was imported in any configuration.

Time to list, find and parse 20 plugins (median of 10 fresh processes): 28 ms normal, 44 ms editable on Windows; 32 and 33 ms on Linux.

## Findings for the real implementation

1. **Use strategy B for everything.** Editable installs only record a link to the source folder, so the manifest is not in their file list.
2. **Don't call `importlib.util.find_spec("rlgym_lab.x")`.** For a dotted name it imports the parent package. `discover.py` walks the parts by hand instead.
3. **The entry point's value must be the package name** (`state-setter = "rlgym_lab_state_setter"`). The [manifest spec](../../docs/specs/plugin-manifest.md) now says so.
4. **setuptools leaves `.toml` files out of wheels by default.** A plugin author who forgets `package-data` gets a plugin that works in editable mode and has no manifest once published. The core should list such a plugin with an error, and the plugin template should include the setting. hatchling and uv_build include the file without configuration.
5. **Python 3.10 has no `tomllib`**, so the core needs `tomli` there.

## Not covered

- Python 3.10, 3.11, 3.13 and 3.14 on Windows (they pass on Linux).
- setuptools' strict editable mode fails on an exFAT drive, because it needs links. This is a setuptools limit, unrelated to discovery.
