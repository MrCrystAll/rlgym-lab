# Spike 3: Native Federation from an installed wheel

Tests [ADR 006](../../docs/adr/006-module-ui-loading.md): can an Angular shell in Tauri load a plugin's prebuilt UI, served by the Python server from inside an installed wheel?

**Result (Windows 10 with WebView2 159, 2026-12-27; Linux with WebKitGTK 2.54.5, 2026-12-28; Tauri 2, Angular 22.3.4, Native Federation 22.3.3): yes, with the same results on both.** The plugin shares the shell's Angular, and the CSP can stay strict. The condition is that the plugin accepts the shell's Angular version. A plugin built for another major version needs a different way to load, which also works.

## Run

Needs `uv`, Node and Rust. Everything is built in the system temp folder (about 2 GB). The first build took a little over two minutes.

```powershell
python spikes/3-native-federation/build.py
```

```powershell
python spikes/3-native-federation/run.py
```

On Linux, see [`spikes/linux`](../linux/README.md).

`run.py` opens a small window three times, for a few seconds each. `build.py --reuse` keeps the Angular builds that already succeeded; don't use it after changing `shell`, `remote` or `sdk`.

## What it does

- `remote/`: a plugin UI (template, styles, a form, a lazy-loaded file), built against several Angular versions. `element/`: a web component without Angular.
- `build.py` puts each prebuilt UI in a wheel and installs the wheels in a venv.
- `python/server.py`: finds the plugins without importing them (spike 1) and serves their files.
- `shell/` and `tauri/`: the shell knows no plugin when it starts. It asks the server for the list, loads each UI, tests it and posts the results. The checks run inside the Tauri window.
- `sdk/`: stands in for `@rlgym-lab/sdk`, with one injection token provided by the shell.

## Loading a plugin's UI

**Component:** the shell creates the plugin's Angular component itself. **Mount:** the plugin exposes a function that starts its own small Angular app in an element the shell provides.

| Plugin built with | Accepts | Component | Mount |
|---|---|---|---|
| Angular 22.3.4 (same as the shell) | `^22.3.0` | works, shared Angular | works, shared Angular |
| Angular 22.2.7 | `^22.2.0` | works, uses the shell's 22.3.4 | works, uses the shell's 22.3.4 |
| Angular 22.2.7 | `22.2.7` only | **fails** (NG0203) | works, own Angular; shell signals don't update |
| Angular 21.2.28 | `^21.2.0` | **fails** (NG0203) | works, own Angular; shell signals don't update |
| No Angular (web component) | | works | |

"Works" covers rendering, styles, events, forms, a lazy-loaded file, the injected SDK value, and the shell's signals and RxJS streams.

With its own Angular copy, a plugin still receives the shell's **RxJS streams**, but not its **signals**. Each Angular copy tracks signals separately.

Wheels are 0.22 to 0.38 MB. They always contain a copy of Angular, which is only downloaded when the shell's can't be used.

## CSP

This policy is enough, with no violation reported:

```
default-src 'self';
script-src 'self' blob:;
connect-src 'self' ipc: http://ipc.localhost http://127.0.0.1:*;
style-src 'self' 'unsafe-inline' http://127.0.0.1:*;
img-src 'self' data: http://127.0.0.1:*
```

- **`blob:` is required.** Native Federation loads modules with `es-module-shims`, which fetches each file and runs it from a `blob:` URL. Without it, even the shell doesn't start.
- **The server is needed in `connect-src`, not in `script-src`**, for the same reason.
- `'unsafe-inline'` for styles is there because Angular adds component styles at runtime. Tauri can add nonces to `style-src`, which would cancel it. That didn't happen here because the shell's `index.html` has no inline `<style>`.

## pnpm on an exFAT drive

| Setup on `D:` (exFAT) | Result |
|---|---|
| pnpm workspace, default | fails: can't create symlinks |
| pnpm workspace, `nodeLinker: hoisted` | fails: still links the workspace packages |
| Same, with `injectWorkspacePackages` | fails the same way |
| npm workspaces | fails the same way |
| Single package, default | fails |
| Single package, `nodeLinker: hoisted` | works |

The monorepo ([ADR 002](../../docs/adr/002-repo-layout.md)) uses a pnpm workspace, so **its checkout must be on NTFS**. This only affects contributors, not users.

## Findings for the real implementation

1. **Plugins must declare an Angular range** (`^22.2.0`), not an exact version. The plugin template and the test kit should enforce it.
2. **Angular releases a new major version regularly**, and a plugin's range stops at the next one. Then loading it as a component fails. Exposing `mount` keeps it working.
3. **The SDK should give plugins RxJS streams, not signals**, as ADR 013 plans.
4. **The server must set the type of `.js` files itself.** Python reads it from the Windows registry, where another program may have changed it.
5. **The server must allow the webview's origin (CORS):** `http://tauri.localhost` on Windows, `tauri://localhost` on Linux.

## Not covered

- Linux on a real desktop, with a graphics card. The test used a virtual screen in Docker.
- WebKitGTK versions older than 2.54.5, which other distributions may have.
- A plugin built with a newer Angular than the shell. It should behave like the 22.2.7-only plugin, since its range excludes the shell's version.
- An installed release build of the app (this used a debug build with the UI embedded).
