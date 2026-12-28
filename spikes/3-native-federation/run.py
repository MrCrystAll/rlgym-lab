"""Open the shell in Tauri under several CSPs and print what worked. Run build.py first.

Throwaway spike code. Each window opens for a few seconds, reports to the server and is closed.
"""

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).parent.resolve()
WORK = Path(tempfile.gettempdir()).resolve() / "rlgym-lab-spike-3"
SERVER = "http://127.0.0.1:*"

BASE = ("default-src 'self'; connect-src 'self' ipc: http://ipc.localhost {s}; img-src 'self' data: {s}; "
        "style-src 'self' 'unsafe-inline' {s}; ").format(s=SERVER)
# name: (policy, directives Tauri must not modify)
POLICIES = {
    "minimal": (BASE + "script-src 'self' blob:", ""),
    "minimal, style-src untouched by Tauri": (BASE + "script-src 'self' blob:", "style-src"),
    "without blob:": (BASE + f"script-src 'self' {SERVER}", ""),
}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def once(policy: str, keep: str) -> dict:
    port, report = free_port(), WORK / "report.json"
    report.unlink(missing_ok=True)
    python = WORK / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    server = subprocess.Popen([python, HERE / "python" / "server.py", str(port), report])
    app = None
    try:
        for _ in range(100):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.1)
        env = {**os.environ, "SPIKE_SERVER": f"http://127.0.0.1:{port}", "SPIKE_CSP": policy}
        if keep:
            env["SPIKE_KEEP"] = keep
        app = subprocess.Popen([WORK / "tauri" / "target" / "debug" / ("spike3.exe" if os.name == "nt" else "spike3")], env=env)
        deadline = time.monotonic() + 20
        while not report.exists() and time.monotonic() < deadline and app.poll() is None:
            time.sleep(0.1)
        return json.loads(report.read_text("utf-8")) if report.exists() else {"fatal": "no report within 20 s"}
    finally:
        for process in (app, server):
            if process:
                process.terminate()
                process.wait()


def main() -> None:
    chosen = sys.argv[1] if len(sys.argv) > 1 else ""
    for name, (policy, keep) in POLICIES.items():
        if chosen in name:
            print(f"\n=== {name}")
            result = once(policy, keep)
            print("CSP in the webview:", re.sub(r"( 'sha256-[^']+')+", " (hashes)", result.pop("csp", "?")))
            print("violations:", result.pop("violations", "?"))
            for plugin, checks in result.pop("results", {}).items():
                ms = checks.pop("ms")
                for way, values in (checks if "mount" in checks else {"element": checks}).items():
                    failed = [k for k, v in values.items() if v is False]
                    outcome = values.get("error") or ("all checks pass" if not failed else f"fails: {', '.join(failed)}")
                    print(f"  {plugin:20}{way:11}{values.get('version', ''):9}{outcome}")
                print(f"  {'':20}loaded and checked in {ms} ms")
            print(result)


if __name__ == "__main__":
    main()
