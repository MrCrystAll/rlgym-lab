# rlgym-lab

A desktop app for understanding [RLGym](https://rlgym.org) agents, built from pip-installable plugins. It is at an early stage: there is nothing to use yet.

- [What it is](docs/index.md)
- [Roadmap](docs/roadmap.md)
- [Architecture decisions](docs/adr/README.md) and [specs](docs/specs/README.md)
- [Contributing](CONTRIBUTING.md) and [code of conduct](CODE_OF_CONDUCT.md)

The design docs are also on the [docs site](https://mrcrystall.github.io/rlgym-lab/docs/).

## Layout

| Folder      | Contents                                                                                   |
| ----------- | ------------------------------------------------------------------------------------------ |
| `packages/` | Python packages (uv workspace): `core` is `rlgym-lab`, the others are `rlgym-lab-<folder>` |
| `frontend/` | npm packages (pnpm workspace): `sdk` for module UIs, `shell` is the Angular app            |
| `desktop/`  | The Tauri app, which shows the shell in a window                                           |
| `spikes/`   | Throwaway experiments, never imported                                                      |

## Development

You need [uv](https://docs.astral.sh/uv/), Node 24, pnpm 12 and Rust, plus [Tauri's system requirements](https://tauri.app/start/prerequisites/). The checkout must be on a drive that supports links: pnpm fails on exFAT.

For Linux, the dev container has everything. Open the folder in an editor that supports dev containers, or run `docker compose run --rm dev bash`. It keeps its own Python environment and Node packages, separate from yours.

| Command                                                                      | Does                                                                                                          |
| ---------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| `uv sync` and `pnpm install`                                                 | Install everything                                                                                            |
| `pnpm start`                                                                 | Open the app, reloading on changes                                                                            |
| `pnpm package`                                                               | Build the installer (Windows) or the AppImage (Linux)                                                         |
| `pnpm check:app`                                                             | Open the packaged app and check that its page and styles show. In the container: `xvfb-run -a pnpm check:app` |
| `pnpm lint`, `pnpm format`, `pnpm test`                                      | Check the frontend                                                                                            |
| `pnpm dev:docs`, `pnpm build:docs`                                           | Show the docs site while you write, or build it and check its links                                           |
| `uv run ruff check`, `uv run ruff format`, `uv run pyright`, `uv run pytest` | Check the Python packages                                                                                     |

In the container, set `APPIMAGE_EXTRACT_AND_RUN=1` before `pnpm package`.

## License

[GNU General Public License](LICENSE), version 3 or any later version (`GPL-3.0-or-later`).
