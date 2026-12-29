# Spike 4: Tauri and the Python server

Tests [ADR 003](../../docs/adr/003-process-model.md): can the Tauri app find the user's Python interpreters, run the server in the chosen one, and never leave a process behind? And [ADR 016](../../docs/adr/016-docs-and-releases.md): can the installed app update itself?

**Result (2026-12-28, Windows 10 with Python 3.12 and 3.15; Debian 13 in Docker with Python 3.10 and 3.15): yes**, with uv and standard venvs, and with spaces and accents in every path. Closing the app stops everything in about half a second. When the server is frozen or the app is killed, nothing is left either, but that takes different code on each system.

**Self-update works too, with a local file server standing in for GitHub Releases.** The real app has since updated itself between two GitHub releases, on both systems.

## Run

Needs `uv` and Rust. Small windows open and close by themselves for about a minute.

```powershell
uv run --no-project --python 3.12 --with psutil python spikes/4-tauri-python-server/run_spike.py --build
```

```powershell
uv run --no-project --python 3.12 --with psutil python spikes/4-tauri-python-server/update_spike.py --build
```

The second one also needs Node. Its first build takes about four minutes. On Windows it installs a small app named "spike4" for the current user, and uninstalls it at the end.

`--build` is only needed the first time and after a change. `--only <text>` runs the matching scenarios. Everything is built in the system temp folder. On Linux, see [`spikes/linux`](../linux/README.md).

## What it does

- `server/`: a dummy `python -m spike_server`, with FastAPI, a WebSocket and one env process. It can hang, freeze or crash on request.
- `tauri/src/python.rs`: finds interpreters and says what each one lacks. `server.rs`: starts and stops the server. `tree.rs`: kills a process with everything it started.
- `ui/`: a plain page with the picker. For tests, it plays one scenario by itself.
- `update_spike.py`: builds signed installers of versions 0.0.1 and 0.0.2 with a throwaway key, installs the first one, and updates it from a local server.
- `run_spike.py`: for each scenario, lists the app's processes, ends the app, then checks which ones survived.

## Starting and stopping

| Scenario | Result, same on Windows and Linux |
|---|---|
| Close the window, or quit | clean stop, app gone in 0.4 to 0.6 s |
| Switch to another interpreter | first server stops cleanly, second starts |
| Env process frozen, close | clean stop of the server, 1.3 to 1.4 s |
| Server hung or frozen, close | killed after the 5 s limit |
| App killed, also with a frozen server or env | nothing left, checked after 1 s |
| Server crashes | the app gets the exit code and the error, and removes the env process |
| Server can't start (missing package) | the app gets the Python error |

"Frozen" means stuck in native code that holds Python's lock (the GIL), so no Python code can run to stop it.

Two controls check the test itself: killing only the process the app started **does** leave Python running, on both systems. And without the right flag, a console window **does** open on Windows.

The server was ready in about 2 s, with four apps running at once.

## Finding interpreters

Found: venvs in the project folder, `PATH`, uv's Pythons and the `py` launcher. Each one is run with a short script, and gets a status:

| Status | Example |
|---|---|
| ready | Python 3.12.16, core 0.0.1 |
| no core | with the command to install it |
| too old | Python 3.9.25; 3.10 or newer is needed |
| not working | a venv whose base Python was uninstalled |

The app can also create a venv and install the core in it. On Debian without `python3-venv`, it passes on Python's own message, which names the package to install. The Browse dialog works on Windows.

## Self-update

Tested with a real installed app on Windows (NSIS installer, for the current user) and an AppImage on Linux, while a Python server was running.

| Case | Result, same on Windows and Linux |
|---|---|
| Newer version | 0.0.1 becomes 0.0.2, restarts by itself and starts the server again |
| No newer version | nothing happens |
| Installer changed by one byte, or cut short | refused, bad signature |
| Installer signed with another key | refused |
| Release missing, or server unreachable | error message |

After every refusal, the app and its Python server keep working. The update took 6 to 20 s, depending on what else the computer was doing. The Windows installer is 3.9 MB; the AppImage is 99 MB, because it contains the webview.

## Findings for the real implementation

1. **Killing the server's process is not enough.** It has env processes, and on Windows a venv's `python.exe` is only a launcher that starts the real Python.
   - **Windows:** put the server in a *job object*, a group the system kills when the app ends, even by a crash. Start it suspended, so nothing escapes before it joins.
   - **Linux:** put it in a process group. That doesn't cover a crash of the app, so each Python process also asks the kernel to be killed with its parent (`prctl`). The env processes must do it too, before any user code. The app must start the server from its main thread, because the kernel watches the thread.
2. **Don't put the whole app in the job object.** The self-update's installer would then be killed with it.
3. **To stop the server, close its stdin.** It works the same on both systems. The server must first move that pipe off stdin, so that programs started by plugins don't inherit it.
4. **To start it, let the server choose its port** and print one marked line on stdout. Everything else on stdout and stderr is a log. The app must keep reading both, and accept text that isn't UTF-8.
5. **A crash of the app kills the server at once**, without a clean stop (7 times out of 7 on each system). Recordings must stay readable when cut at any point.
6. **Tell interpreters apart by `sys.prefix`**, not by resolving links: on Linux a venv's `python` is a link to its base.
7. **Closing the app on Windows leaves WebView2 processes for 2 to 9 seconds.** They end by themselves.
8. **The CSP also needs `ws://127.0.0.1:*`** in `connect-src`, for the WebSocket.
9. **Updating on Windows skips the app's normal exit code.** The updater ends the app directly, so the server must be stopped in its `on_before_exit` hook. Without the hook, the app didn't stop the server itself. It still ended cleanly in the test, but only because its stdin closed too; don't rely on that.
10. **An AppImage passes its own folders to the programs it starts**, through `LD_LIBRARY_PATH`, `PYTHONPATH`, `PATH` and others. The user's Python could then load the app's libraries. The app must remove these folders and keep the user's own values (`remove_appimage` in `python.rs`).
11. **The updater's signing key can't be replaced easily.** Installed apps only accept updates signed with it, so it needs a safe backup.
12. **To decide: nothing protects the server from other local programs or web pages.** CORS doesn't cover WebSockets. The "ready" line could carry a secret that the UI sends back. Not tested.

## Not covered

- Self-update from GitHub Releases while a Python server is running.
- Windows code signing. It is separate from the updater's signature; without it, Windows may warn at the first install.
- Updating a `.deb` or `.rpm` install.
- conda (the code looks for it, but it isn't installed here), and the Microsoft Store's placeholder `python.exe`.
- The Browse dialog on Linux, and a real Linux desktop.
- Logging off or shutting down the computer with the app open.
