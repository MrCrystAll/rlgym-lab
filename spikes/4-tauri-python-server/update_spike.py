"""Build signed installers of versions 0.0.1 and 0.0.2, then update from one to the other.

Throwaway spike code. Needs uv, Node and Rust. A local file server stands in for GitHub Releases.
On Windows it installs a small app named "spike4" for the current user, and uninstalls it at the end.
"""

import argparse
import concurrent.futures
import functools
import http.server
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

from run_spike import HERE, WIN, WORK, base, names_of, run, wait_file

UP = WORK / "update"
SITE = UP / "site"
PROJECT = UP / "my project é"
PYTHON = PROJECT / "venv" / ("Scripts/python.exe" if WIN else "bin/python")
INSTALLED = UP / "installed app é"
OLD, NEW = "0.0.1", "0.0.2"
PLATFORM = "windows-x86_64" if WIN else "linux-x86_64"
CLI = ("npx", "-y", "@tauri-apps/cli@2")


def tauri(*args: object, **env: str) -> None:
    npx = shutil.which(CLI[0])
    run(npx, *CLI[1:], *args, cwd=UP / "src" / "tauri",
        env={**os.environ, "CI": "true", "APPIMAGE_EXTRACT_AND_RUN": "1", "CARGO_TARGET_DIR": str(WORK / "target"), **env})


def installer(version: str) -> Path:
    return UP / f"spike4-{version}{'-setup.exe' if WIN else '.AppImage'}"


def build() -> None:
    for name in ("tauri", "ui"):
        shutil.copytree(HERE / name, UP / "src" / name, dirs_exist_ok=True)
    for key in ("good", "other"):
        tauri("signer", "generate", "--ci", "-p", "", "-f", "-w", UP / f"{key}.key")
    signing = {"TAURI_SIGNING_PRIVATE_KEY": (UP / "good.key").read_text(), "TAURI_SIGNING_PRIVATE_KEY_PASSWORD": ""}
    for version in (OLD, NEW):
        config = UP / "config.json"
        config.write_text(json.dumps({"version": version, "plugins": {"updater": {"pubkey": (UP / "good.key.pub").read_text()}}}))
        tauri("build", "--config", config, "--bundles", "nsis" if WIN else "appimage", **signing)
        folder = WORK / "target" / "release" / "bundle" / ("nsis" if WIN else "appimage")
        found = next(folder.glob(f"*{version}*.exe" if WIN else f"*{version}*.AppImage"))
        shutil.copy2(found, installer(version))
        shutil.copy2(f"{found}.sig", f"{installer(version)}.sig")
    # The same installer signed by somebody else.
    shutil.copy2(installer(NEW), UP / "other-signer.bin")
    tauri("signer", "sign", "-f", UP / "other.key", "-p", "", UP / "other-signer.bin")


def build_venv() -> None:
    shutil.rmtree(PROJECT, ignore_errors=True)
    PROJECT.mkdir(parents=True)
    run("uv", "build", "--wheel", "--out-dir", UP / "wheel", HERE / "server")
    run("uv", "venv", "--python", base("3.12" if WIN else "3.10"), PROJECT / "venv")
    run("uv", "pip", "install", "--python", PYTHON, next((UP / "wheel").glob("*.whl")))


def publish(name: str, port: int, version: str = NEW, file: bytes | None = None, signature: str | None = None) -> str:
    """Put one release on the local server and return the address of its latest.json."""
    folder = SITE / name
    folder.mkdir(parents=True)
    (folder / installer(NEW).name).write_bytes(file or installer(NEW).read_bytes())
    address = f"http://127.0.0.1:{port}/{name}"
    (folder / "latest.json").write_text(json.dumps({"version": version, "platforms": {PLATFORM: {
        "signature": signature or Path(f"{installer(NEW)}.sig").read_text(), "url": f"{address}/{installer(NEW).name}"}}}))
    return f"{address}/latest.json"


def attempt(name: str, url: str, updates: bool, naive: bool = False) -> tuple[bool, str]:
    out = UP / "runs" / name.replace(" ", "-")
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    if WIN:
        app_path = INSTALLED / "spike4.exe"
    else:
        app_path = out / "folder é" / "spike4.AppImage"
        app_path.parent.mkdir()
        shutil.copy2(installer(OLD), app_path)
        app_path.chmod(0o755)
    auto = {"update": url, "from": OLD, "python": str(PYTHON), "cwd": str(PROJECT), "out": str(out)}
    env = {**os.environ, "SPIKE_AUTO": json.dumps(auto), "WEBVIEW2_USER_DATA_FOLDER": str(out / "webview")}
    if naive:
        env["SPIKE_NAIVE"] = "1"
    env.pop("VIRTUAL_ENV", None)
    if not WIN:
        env["LD_LIBRARY_PATH"] = "/opt/user-libs"  # the user's own value must reach their Python, and nothing else
    with open(out / "output.txt", "wb") as output:
        app = subprocess.Popen([app_path], env=env, cwd=out, stdout=output, stderr=output)
    problems, notes = [], []
    before = wait_file(out / f"running-{OLD}.json", 60, app)
    if before is None:
        return False, "no report from the page: " + (out / "output.txt").read_text("utf-8", "replace")[-500:]
    family = [p for p in psutil.Process(before["pid"]).children(recursive=True) if "python" in p.name().lower()]
    if not WIN and before["server"]["env"] != {"LD_LIBRARY_PATH": "/opt/user-libs"}:
        problems.append(f"server environment: {before['server']['env']}")
    start = time.monotonic()
    (out / "go").touch()
    if updates:
        report, end = out / f"running-{NEW}.json", time.monotonic() + 60
        while not report.exists() and time.monotonic() < end:
            time.sleep(0.05)
        if not report.exists():
            result = (out / "result.json").read_text() if (out / "result.json").exists() else "none"
            return False, f"the new version never started; result: {result}; " + (out / "output.txt").read_text("utf-8", "replace")[-500:]
        after = json.loads(report.read_text("utf-8"))
        notes.append(f"{before['version']} to {after['version']} in {time.monotonic() - start:.1f} s, server running again")
        clean = (out / f"clean stop {OLD}.txt").exists()
        controlled = (out / f"stopped-{OLD}.json").exists()
        notes.append(f"first server: {'stopped by the app' if controlled else 'NOT stopped by the app'}, clean stop: {clean}")
        if controlled == naive or not (clean or naive):
            problems.append("unexpected end of the first server")
        try:
            psutil.Process(after["pid"]).wait(15)
        except psutil.NoSuchProcess:
            pass
        except psutil.TimeoutExpired:
            problems.append("the new version did not close")
        if not (out / f"clean stop {NEW}.txt").exists():
            problems.append("the second server was not stopped cleanly")
    else:
        app.wait(30)
        result = json.loads((out / "result.json").read_text("utf-8"))
        notes.append(f"{result.get('error') or result}")
        if ("error" in result) == (name == "no newer version") or not result["serverStillWorks"]:
            problems.append(str(result))
    time.sleep(1)
    left = names_of([p for p in family if p.is_running() and p.status() != psutil.STATUS_ZOMBIE])
    if left:
        problems.append(f"LEFT RUNNING: {left}")
    return not problems, "; ".join(notes + [f"PROBLEM: {p}" for p in problems])


def registered() -> str | None:
    """The version Windows lists in "Apps & features"."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall\spike4") as key:
            return winreg.QueryValueEx(key, "DisplayVersion")[0]
    except FileNotFoundError:
        return None


def install_old() -> None:
    # /S silent, /NS no shortcuts, /D= the folder: last, and without quotes even with spaces.
    subprocess.run(f'"{installer(OLD)}" /S /NS /D={INSTALLED}', check=True)
    assert registered() == OLD and (INSTALLED / "spike4.exe").exists()


def uninstall() -> None:
    if (INSTALLED / "uninstall.exe").exists():
        subprocess.run([INSTALLED / "uninstall.exe", "/S"], check=True)
        end = time.monotonic() + 20
        while (registered() or (INSTALLED / "spike4.exe").exists()) and time.monotonic() < end:
            time.sleep(0.2)
    print(f"uninstalled: {registered() is None and not (INSTALLED / 'spike4.exe').exists()}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--build-only", action="store_true")
    args = parser.parse_args()
    UP.mkdir(parents=True, exist_ok=True)
    if args.build or args.build_only:
        with concurrent.futures.ThreadPoolExecutor() as pool:
            for future in [pool.submit(build), pool.submit(build_venv)]:
                future.result()
        print("built:", ", ".join(f"{installer(v).name} {installer(v).stat().st_size / 1e6:.1f} MB" for v in (OLD, NEW)))
        if args.build_only:
            return
    shutil.rmtree(SITE, ignore_errors=True)
    SITE.mkdir()

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *_: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(SITE)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_port
    data = installer(NEW).read_bytes()
    changed = data[:-1] + bytes([data[-1] ^ 1])
    other = Path(f"{UP / 'other-signer.bin'}.sig").read_text()
    refused = {
        "no newer version": publish("same", port, version=OLD),
        "one byte changed": publish("changed", port, file=changed),
        "signed with another key": publish("other", port, signature=other),
        "download cut short": publish("short", port, file=data[: len(data) // 2]),
        "no such release": f"http://127.0.0.1:{port}/nothing/latest.json",
        "server unreachable": "http://127.0.0.1:9/latest.json",
    }
    good = publish("good", port)
    results = {}
    try:
        if WIN:
            install_old()
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            results = dict(zip(refused, pool.map(lambda item: attempt(*item, updates=False), refused.items())))
        if WIN and registered() != OLD:
            results["still the old version"] = (False, str(registered()))
        results["update"] = attempt("update", good, updates=True)
        if WIN:
            results["Windows lists the new version"] = (registered() == NEW, str(registered()))
            install_old()
            results["CONTROL without on_before_exit"] = attempt("control", good, updates=True, naive=True)
    finally:
        if WIN:
            uninstall()
    for name, (ok, text) in results.items():
        print(f"{'ok  ' if ok else 'FAIL'} {name}: {text}")
    failed = not all(ok for ok, _ in results.values())
    print(f"\nRESULT: {'FAIL' if failed else 'PASS'} ({len(results)} checks)")
    sys.exit(failed)


if __name__ == "__main__":
    main()
