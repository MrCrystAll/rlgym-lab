# 016. Docs and releases

- **Status:** Decided
- **Date:** 2026-12-20

## Context

rlgym-lab is for the RLGym community, so newcomers and plugin authors both need documentation, and releases must be easy to install and to update.

## Decision

- **Two sites:** a less technical **landing site** for newcomers, leading to the **technical docs** built with **Zensical**. The API reference is generated from docstrings with mkdocstrings (Sphinx-style docstrings are supported); TypeDoc covers the SDK. Both deploy to GitHub Pages from CI.
- **Python packages:** published to PyPI with **trusted publishing** from GitHub Actions.
- **The app:** installers for each OS on **GitHub Releases**. The app **updates itself** with the Tauri updater plugin (signed builds + `latest.json`).
- Every phase ships its docs and a changelog per package.

## Alternatives considered

- **MkDocs Material:** the first choice, replaced in 2026-12 before the site was built. It is no longer developed and is reaching its end of life; Zensical is its successor, by the same team, and reads the same Markdown. Zensical is still in beta, so its version is pinned.
- **Sphinx:** more powerful, but reStructuredText is harder to get into.
- **Manual uploads:** error-prone and not reproducible.

## Consequences

Python plugins can't self-update (they live in the user's env); the app checks PyPI and tells the user which plugins have updates.

## Spike result

Validated by spike (2026-12), for self-update, on Windows (NSIS installer) and Linux (AppImage, in Docker): with a local file server in place of GitHub Releases, the installed app updates itself, restarts and starts its Python server again. It refuses installers that were changed, cut short or signed with another key, and keeps working. The real app then updated itself between two GitHub releases (0.0.1 to 0.0.2), signed in GitHub Actions, on both systems. It was not running a Python server yet. The signing job is separate from the build, and each signature is only valid for one version. See [`spikes/4-tauri-python-server`](https://github.com/MrCrystAll/rlgym-lab/blob/master/spikes/4-tauri-python-server/README.md).
