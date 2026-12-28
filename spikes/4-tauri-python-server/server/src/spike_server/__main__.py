"""Dummy server: FastAPI, a WebSocket and one env process. Throwaway spike code.

Prints one ``RLGYM_LAB {"port": ...}`` line on stdout once ready. Stops when stdin closes.
"""

import argparse
import asyncio
import contextlib
import json
import multiprocessing
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import uvicorn
from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware

from spike_server import env
from spike_server.lifetime import die_with_parent, freeze, on_stdin_closed

parser = argparse.ArgumentParser()
parser.add_argument("--marker", type=Path, required=True, help="written on a clean stop")
parser.add_argument("--app-pid", type=int, required=True)
parser.add_argument("--frozen-env", action="store_true")
parser.add_argument("--broken", action="store_true", help="fail like a plugin with a missing package")


def main() -> None:
    args = parser.parse_args()
    die_with_parent(args.app_pid)
    if args.broken:
        import package_that_is_missing  # noqa: F401
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))  # the system picks a free port
    sock.listen()
    context = multiprocessing.get_context("spawn")

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI):
        ready, stop = context.Event(), context.Event()
        process = context.Process(target=env.main, args=(os.getpid(), args.frozen_env, ready, stop))
        process.start()
        ready.wait(30)
        print("noise from a plugin, é", flush=True)
        os.write(1, b"not utf-8: \xe9\n")
        print("RLGYM_LAB " + json.dumps({"port": sock.getsockname()[1]}), flush=True)
        yield
        stop.set()
        process.join(1)
        if process.is_alive():
            process.kill()
            process.join()
        args.marker.write_text("clean", "utf-8")

    app = FastAPI(lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=["http://tauri.localhost", "tauri://localhost"],
                       allow_methods=["*"], allow_headers=["*"])

    @app.get("/whoami")
    def whoami() -> dict:
        start = time.perf_counter()  # a program started by a plugin must not hang on our stdin
        subprocess.run([sys.executable, "-c", "print('child')"], timeout=15, check=True)
        return {"pid": os.getpid(), "prefix": sys.prefix, "version": sys.version.split()[0], "cwd": os.getcwd(),
                "env": {k: v for k, v in os.environ.items() if ".mount_" in v or k in ("LD_LIBRARY_PATH", "PYTHONPATH")},
                "subprocess_ms": round((time.perf_counter() - start) * 1000)}

    @app.post("/do/{what}")
    async def do(what: str) -> None:
        def act() -> None:
            if what == "crash":
                print("the server is about to crash", file=sys.stderr, flush=True)
                os._exit(3)
            {"hang": lambda: time.sleep(3600), "freeze": freeze}[what]()
        asyncio.get_running_loop().call_later(0.3, act)

    @app.websocket("/ws")
    async def ws(websocket: WebSocket) -> None:
        await websocket.accept()
        with contextlib.suppress(Exception):
            while True:
                await websocket.send_json({"time": time.time()})
                await asyncio.sleep(0.05)

    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", timeout_graceful_shutdown=2))

    def stop() -> None:
        server.should_exit = True

    on_stdin_closed(stop)
    server.run(sockets=[sock])


if __name__ == "__main__":
    main()
