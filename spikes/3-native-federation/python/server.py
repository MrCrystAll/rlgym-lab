"""Serves plugin UIs from inside their installed wheels. Throwaway spike code.

Usage: ``python server.py <port> <report file>``. Exits once the shell has posted its report.
"""

import mimetypes
import os
import sys
import tomllib
from importlib.metadata import entry_points
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

# Windows takes these from the registry, where another program may have changed them.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")


def package_folder(name: str) -> Path:
    """Locate a package without importing it (see spike 1)."""
    search = None
    parts = name.split(".")
    for i in range(len(parts)):
        full = ".".join(parts[: i + 1])
        spec = next(s for f in sys.meta_path if (s := f.find_spec(full, search)))
        search = list(spec.submodule_search_locations)
    return Path(search[0])


def main() -> None:
    port, report = int(sys.argv[1]), Path(sys.argv[2])
    app = FastAPI()
    # The webview's origin: http://tauri.localhost on Windows, tauri://localhost on Linux.
    app.add_middleware(CORSMiddleware, allow_origins=["http://tauri.localhost", "tauri://localhost"],
                       allow_methods=["*"], allow_headers=["*"])
    plugins = []
    for ep in sorted(entry_points(group="rlgym_lab.plugins"), key=lambda e: e.name):
        folder = package_folder(ep.value)
        manifest = tomllib.loads((folder / "rlgym_lab.toml").read_text("utf-8"))
        ui = manifest["ui"]
        root = folder / Path(ui["remote_entry"]).parts[0]
        app.mount(f"/plugins/{ep.name}/{root.name}", StaticFiles(directory=root))
        plugins.append({**manifest["plugin"], "ui": ui})
        assert ep.value not in sys.modules

    @app.get("/plugins")
    def list_plugins() -> list[dict]:
        return plugins

    @app.post("/report")
    async def save(request: Request) -> None:
        report.with_suffix(".tmp").write_bytes(await request.body())
        os.replace(report.with_suffix(".tmp"), report)

    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
