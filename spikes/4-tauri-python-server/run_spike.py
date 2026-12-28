"""Build the app and the venvs, then run every scenario and check what is left running.

Throwaway spike code. Needs uv and Rust. See README.md.
"""

import argparse
import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).parent.resolve()
WIN = os.name == "nt"
WORK = Path(tempfile.gettempdir()).resolve() / "rlgym-lab-spike-4"
PROJECT = WORK / "my project é"
APP = WORK / "app folder é" / ("spike4.exe" if WIN else "spike4")
VERSIONS = ("3.12", "3.15") if WIN else ("3.10", "3.15")


def run(*args: object, **kwargs: object) -> str:
    result = subprocess.run([str(a) for a in args], capture_output=True, text=True, encoding="utf-8", errors="replace", **kwargs)
    if result.returncode:
        raise RuntimeError(f"FAILED: {args}\n{result.stdout[-3000:]}\n{result.stderr[-3000:]}")
    return result.stdout.strip()


def python(venv: str) -> Path:
    return PROJECT / venv / ("Scripts/python.exe" if WIN else "bin/python")


def base(version: str) -> str:
    return run("uv", "python", "find", "--no-project", "--managed-python" if not WIN else "--system", version, cwd=WORK)


def build_app() -> None:
    shutil.copytree(HERE / "tauri", WORK / "src" / "tauri", dirs_exist_ok=True)
    shutil.copytree(HERE / "ui", WORK / "src" / "ui", dirs_exist_ok=True)
    run("cargo", "build", "--manifest-path", WORK / "src" / "tauri" / "Cargo.toml",
        env={**os.environ, "CARGO_TARGET_DIR": str(WORK / "target")})
    APP.parent.mkdir(exist_ok=True)
    shutil.copy2(WORK / "target" / "debug" / APP.name, APP)


def build_venvs() -> None:
    shutil.rmtree(PROJECT, ignore_errors=True)
    PROJECT.mkdir(parents=True)
    run("uv", "build", "--wheel", "--out-dir", WORK / "wheel", HERE / "server")
    wheel = next((WORK / "wheel").glob("*.whl"))
    for version in VERSIONS:
        run("uv", "venv", "--python", base(version), PROJECT / f"uv {version}")
        run(base(version), "-m", "venv", PROJECT / f"venv {version}")
        for kind in ("uv", "venv"):
            run("uv", "pip", "install", "--python", python(f"{kind} {version}"), wheel)
    run("uv", "venv", "--python", base(VERSIONS[0]), PROJECT / "no core")
    run("uv", "venv", "--python", "3.9", PROJECT / "too old",
        env={**os.environ, "UV_PYTHON_INSTALL_DIR": str(WORK / "pythons"), "UV_PYTHON_INSTALL_REGISTRY": "0"})
    # As after uninstalling the base Python. Not with uv: its Windows launcher ignores pyvenv.cfg's "home".
    run(base(VERSIONS[0]), "-m", "venv", PROJECT / "broken")
    if WIN:
        config = PROJECT / "broken" / "pyvenv.cfg"
        config.write_text("\n".join("home = C:\\gone" if line.startswith("home") else line
                                    for line in config.read_text("utf-8").splitlines()), "utf-8")
    else:
        python("broken").unlink()
        python("broken").symlink_to("/gone/python3")


def visible_windows(pids: set[int]) -> int:
    """Count visible windows of these processes (a console window belongs to its program)."""
    if not WIN:
        return 0
    import ctypes
    from ctypes import wintypes
    count = 0

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(window: int, _: int) -> bool:
        nonlocal count
        pid = wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(window, ctypes.byref(pid))
        count += pid.value in pids and bool(ctypes.windll.user32.IsWindowVisible(window))
        return True

    ctypes.windll.user32.EnumWindows(each, 0)
    return count


def answer_dialog(app: subprocess.Popen, path: Path) -> None:
    """Type a path in the app's file dialog and press Open."""
    import ctypes
    from ctypes import wintypes
    user = ctypes.WinDLL("user32")
    user.FindWindowExW.restype = user.GetDlgItem.restype = wintypes.HWND
    user.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    user.GetDlgItem.argtypes = [wintypes.HWND, ctypes.c_int]
    user.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    end = time.monotonic() + 30
    while time.monotonic() < end:
        dialog = user.FindWindowExW(None, None, "#32770", "Choose a Python interpreter")
        pid = wintypes.DWORD()
        if dialog and user.GetWindowThreadProcessId(wintypes.HWND(dialog), ctypes.byref(pid)) and pid.value == app.pid:
            time.sleep(1)
            edit = user.GetDlgItem(dialog, 1148)
            text = ctypes.create_unicode_buffer(str(path))
            user.SendMessageW(edit, 0x000C, 0, ctypes.addressof(text))  # WM_SETTEXT
            user.SendMessageW(dialog, 0x0111, 1, 0)  # WM_COMMAND, IDOK
            return
        time.sleep(0.2)


def wait_file(path: Path, seconds: float, app: subprocess.Popen) -> dict | None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if path.exists():
            return json.loads(path.read_text("utf-8"))
        if app.poll() is not None and not path.exists():
            return None
        time.sleep(0.05)
    return None


# name: (page options, extra server arguments, environment, what must be true)
def scenarios() -> dict[str, dict]:
    first, last = VERSIONS
    result = {}
    for venv in (f"uv {first}", f"venv {first}", f"uv {last}", f"venv {last}"):
        result[f"close, {venv}"] = {"auto": {"python": venv, "end": "close"}, "clean": True}
    v = f"venv {first}"
    result |= {
        "quit": {"auto": {"python": v, "end": "quit"}, "clean": True},
        "app killed": {"auto": {"python": v, "end": "kill"}},
        **{f"app killed, again {i}": {"auto": {"python": v, "end": "kill"}} for i in range(1, 6)},
        "server hangs, close": {"auto": {"python": v, "do": "hang", "end": "close"}, "forced": True},
        "server frozen, close": {"auto": {"python": v, "do": "freeze", "end": "close"}, "forced": True},
        "server frozen, app killed": {"auto": {"python": v, "do": "freeze", "end": "kill"}},
        "env frozen, close": {"auto": {"python": v, "end": "close"}, "args": ["--frozen-env"], "clean": True},
        "env frozen, app killed": {"auto": {"python": v, "end": "kill"}, "args": ["--frozen-env"]},
        "server crashes": {"auto": {"python": v, "do": "crash", "end": "report exit"}, "args": ["--frozen-env"]},
        "server can't start": {"auto": {"python": v, "end": "close"}, "args": ["--broken"], "fails": True},
        "switch interpreter": {"auto": {"first": f"uv {last}", "python": v, "end": "close"}, "clean": True},
        "find interpreters": {"auto": {"project": True, "end": "close"}},
        "create a venv": {"auto": {"create": base(first), "end": "close"}},
        "CONTROL naive kill": {"auto": {"python": v, "do": "freeze", "end": "close"}, "args": ["--frozen-env"],
                               "env": {"SPIKE_NAIVE": "1"}, "control": True},
    }
    if WIN:
        result["browse"] = {"auto": {"browse": True, "end": "close"}}
        result["CONTROL console window"] = {"auto": {"python": v, "end": "close"}, "env": {"SPIKE_CONSOLE": "1"},
                                            "clean": True, "windows": True}
    else:
        result["create a venv, base without pip"] = {"auto": {"create": "/usr/bin/python3", "end": "close"}, "nopip": True}
    return result


def names_of(processes: list) -> list[str]:
    import psutil
    names = []
    for process in processes:
        try:
            names.append(process.name())
        except psutil.NoSuchProcess:
            pass
    return names


def scenario(name: str, spec: dict) -> tuple[bool, str]:
    import psutil
    out = WORK / "runs" / "".join(c if c.isalnum() else "-" for c in name)
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    marker = out / "clean stop.txt"
    auto = {**spec["auto"], "out": str(out), "cwd": str(PROJECT), "args": ["--marker", str(marker), *spec.get("args", [])]}
    for key in ("python", "first"):
        if key in auto:
            auto[key] = str(python(auto[key]))
    if "project" in auto:
        auto["project"] = str(PROJECT)
    if "create" in auto:
        auto["create"] = {"base": auto["create"], "folder": str(out / "new venv é"), "package": str(next((WORK / "wheel").glob("*.whl")))}
    env = {**os.environ, "SPIKE_AUTO": json.dumps(auto), "WEBVIEW2_USER_DATA_FOLDER": str(out / "webview"), **spec.get("env", {})}
    for variable in ("VIRTUAL_ENV", "PYTHONPATH"):
        env.pop(variable, None)
    problems, notes = [], []
    app = subprocess.Popen([APP], env=env, cwd=out, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    family = []
    try:
        if "browse" in auto:
            answer_dialog(app, python(f"uv {VERSIONS[0]}"))
        running = wait_file(out / "running.json", 60, app)
        if running is None or "failed" in running:
            return False, f"no report from the page: {running}"
        family = psutil.Process(app.pid).children(recursive=True)
        pythons = []
        for process in family:
            try:
                if "python" in process.name().lower():
                    pythons.append(process)
            except psutil.Error:
                pass
        server = running.get("server")
        if "python" in auto and not spec.get("fails"):
            if server is None:
                return False, f"server not started: {running}"
            if Path(server["prefix"]) != Path(auto["python"]).parents[1] or Path(server["cwd"]) != PROJECT:
                problems.append(f"wrong interpreter or folder: {server}")
            notes.append(f"Python {server['version']}, ready in {running['startMs']} ms, {len(pythons)} Python processes")
            windows = visible_windows({p.pid for p in pythons})
            if bool(windows) != spec.get("windows", False):
                problems.append(f"{windows} console windows")
        if spec.get("fails"):
            log = "\n".join(running["startError"]["log"])
            if "package_that_is_missing" not in log:
                problems.append(f"no useful error: {running}")
            notes.append("the app got: " + log.splitlines()[-1])
        if "first" in auto:
            old = psutil.pid_exists(running["first"]["pid"])
            notes.append(f"first server {running['first']['version']} stopped in {running['firstExit']['ms']} ms")
            if old or running["firstExit"]["forced"]:
                problems.append("the first server was not stopped cleanly")
        if "project" in auto:
            wanted = {f"{k} {v}": "ready" for k in ("uv", "venv") for v in VERSIONS}
            wanted |= {"no core": "no core", "too old": "too old", "broken": "not working"}
            got = {Path(i["path"]).parents[1].name: i["status"] for i in running["list"] if str(PROJECT) in i["path"]}
            if got != wanted:
                problems.append(f"expected {wanted}, got {got}")
            notes += [f"\n      {i['status']:12}{i['path'].replace(str(PROJECT), '<project>')}: {' '.join(i['detail'].split())[:150]}"
                      for i in running["list"]]
        if "browse" in auto:
            browsed = running["browsed"] or {}
            notes.append(f"{browsed.get('path')}: {browsed.get('status')}")
            if browsed.get("status") != "ready" or Path(browsed["path"]) != python(f"uv {VERSIONS[0]}"):
                problems.append(f"wrong choice: {browsed}")
        if "create" in auto:
            created = running["created"]
            if spec.get("nopip"):
                if "venv" not in str(created.get("error")):
                    problems.append(f"expected an explanation: {created}")
            elif created.get("status") != "ready":
                problems.append(f"not created: {created}")
            notes.append(" ".join(str(created.get("detail") or created.get("error")).split())[:300])

        start = time.monotonic()
        if auto["end"] == "kill":
            app.kill()
        (out / "go").touch()
        if auto["end"] == "report exit":  # the app stays open: it must notice and clean up by itself
            exit_ = wait_file(out / "exited.json", 10, app)
            time.sleep(0.5)
            if not exit_ or exit_["code"] != 3 or "about to crash" not in "\n".join(exit_["log"]):
                problems.append(f"the app did not see the crash: {exit_}")
            family = pythons
        else:
            app.wait(20)
            notes.append(f"app gone in {time.monotonic() - start:.1f} s")
            time.sleep(1)
        if auto["end"] == "kill":
            notes.append(f"clean stop anyway: {'yes' if marker.exists() else 'no'}")
        stopped = json.loads((out / "stopped.json").read_text("utf-8")) if (out / "stopped.json").exists() else None
        if "forced" in spec and not (stopped and stopped["forced"]):
            problems.append(f"expected a forced stop: {stopped}")
        if spec.get("clean") and not (marker.exists() and stopped and not stopped["forced"] and stopped["code"] == 0):
            problems.append(f"not a clean stop: {stopped}")
        def alive() -> list:
            result = []
            for process in family:
                try:
                    if process.is_running() and process.status() != psutil.STATUS_ZOMBIE:
                        result.append(process)
                except psutil.NoSuchProcess:  # it ended between the two calls
                    pass
            return result
        left = alive()
        if left and not any("python" in name.lower() for name in names_of(left)):  # the system webview ends on its own time
            while alive() and time.monotonic() < start + 20:
                time.sleep(0.1)
            left = alive()
            notes.append(f"webview gone in {time.monotonic() - start:.1f} s")
        names = ", ".join(names_of(left))
        if spec.get("control"):
            notes.append(f"left running: {names or 'nothing'}")
            if not left:
                problems.append("the control left nothing, so this test proves nothing")
        elif left:
            problems.append(f"LEFT RUNNING: {names}")
    finally:
        for process in [*family, psutil.Process(app.pid) if app.poll() is None else None]:
            try:
                if process and process.is_running():
                    process.kill()
            except psutil.Error:
                pass
    return not problems, "; ".join(notes + [f"PROBLEM: {p}" for p in problems])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", action="store_true", help="build the app and the venvs first")
    parser.add_argument("--build-only", action="store_true")
    parser.add_argument("--only", default="", help="run only scenarios containing this text")
    args = parser.parse_args()
    WORK.mkdir(exist_ok=True)
    if args.build or args.build_only:
        with concurrent.futures.ThreadPoolExecutor() as pool:
            for future in [pool.submit(build_app), pool.submit(build_venvs)]:
                future.result()
        if args.build_only:
            return
    chosen = {n: s for n, s in scenarios().items() if args.only in n}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = dict(zip(chosen, pool.map(lambda item: scenario(*item), chosen.items())))
    for name, (ok, text) in results.items():
        print(f"{'ok  ' if ok else 'FAIL'} {name}: {text}")
    failed = [n for n, (ok, _) in results.items() if not ok]
    print(f"\nRESULT: {'FAIL' if failed else 'PASS'} ({len(results)} scenarios)")
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()
