# Contributing to rlgym-lab

Thanks for your interest! The project is at an early stage: the design is written down, but there is no feature code yet. The most useful contributions right now are:

- **Feedback on the design.** Read the [decisions](docs/adr/README.md) and [specs](docs/specs/README.md), and [open an issue](https://github.com/MrCrystAll/rlgym-lab/issues) if something wouldn't work for your RLGym setup.
- **Fixes** to the docs, the build or the tooling.

For anything larger, open an issue before writing code, so that we agree on the approach first. The [roadmap](docs/roadmap.md) shows what comes next.

Everyone taking part follows the [code of conduct](CODE_OF_CONDUCT.md).

## Set up

The [README](README.md#development) lists the tools you need and the commands. Then:

```sh
uv sync
pnpm install
```

On Linux, the dev container has everything installed. macOS isn't supported for now.

## Check your change

CI runs these on every pull request. Run the ones for the part you changed:

| Part                     | Commands                                                                                                             |
| ------------------------ | -------------------------------------------------------------------------------------------------------------------- |
| Python (`packages/`)     | `uv run ruff check`, `uv run ruff format --check`, `uv run pyright`, `uv run pytest`                                 |
| Frontend (`frontend/`)   | `pnpm lint`, `pnpm format:check`, `pnpm build`, `pnpm test`                                                          |
| Desktop app (`desktop/`) | `pnpm package`, `pnpm check:app`, then in `desktop/`: `cargo fmt --check` and `cargo clippy --locked -- -D warnings` |
| Docs (`docs/`)           | `pnpm build:docs`                                                                                                    |

`pnpm format` and `uv run ruff format` fix formatting for you.

## Conventions

- Python code works on 3.10 and newer, has type hints, and uses Sphinx-style docstrings (`:param:`, `:type:`, `:return:`). The API reference is generated from them.
- New behavior comes with a test.
- Code in `spikes/` is throwaway: nothing else may import it.

## Changing the design

The specs are the source of truth for formats and APIs. If your code needs a spec to change, say so in an issue first, then change the spec and the code in the same pull request.

Decisions that shape the project are recorded as ADRs (architecture decision records). To propose one, copy [`docs/adr/000-template.md`](docs/adr/000-template.md) to the next free number, leave its status as **Proposed**, and open a pull request. To change a decided one, open an issue explaining what no longer holds.

## Writing docs

`pnpm dev:docs` shows the site while you write.

- Add new pages to `nav` in `zensical.toml`, otherwise they don't appear in the menu.
- Indent nested lists by 4 spaces. With 2, they look right on GitHub but come out flat on the site.
- To link to a file outside `docs/`, use its full GitHub address.

## Pull requests

Keep each one to a single change, and say what it does and why. CI has to pass before it is merged.

By contributing, you agree that your work is licensed under the project's license, [GPL-3.0-or-later](LICENSE).

## Releasing (maintainers)

**The app:** raise `version` in `desktop/tauri.conf.json`, merge it to `master`, then start the "Release the app" workflow on GitHub. It builds the installers, signs them and publishes them on GitHub Releases. Installed apps offer the new version the next time they start.

**A Python package:** raise the version in its `pyproject.toml`, merge it, then start "Release a Python package".

### The app's signing key

Installed apps only accept updates signed with the project's key. If it is lost, they can never update again, so keep a backup of the key and its password outside this computer. Never commit it. To create it, once:

```sh
pnpm exec tauri signer generate -w <a folder outside the repo>/rlgym-lab.key
```

- The content of `rlgym-lab.key.pub` goes in `desktop/tauri.conf.json`, in `plugins.updater.pubkey`.
- The content of `rlgym-lab.key` and its password go in the secrets of the repo's `app-release` environment, as `TAURI_SIGNING_PRIVATE_KEY` and `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`.
