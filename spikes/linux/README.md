# Running the spikes on Linux, in Docker

One image with everything spikes 1 to 4 need: Debian 13, Python 3.10 to 3.15, uv, Node 24, Rust, WebKitGTK and a virtual screen (Xvfb). It is throwaway; the project's dev container ([ADR 002](../../docs/adr/002-repo-layout.md)) comes later.

Run these from the repo root, with Docker started. The image takes 3.6 GB.

```powershell
docker build -t rlgym-lab-spikes spikes/linux
```

**Spike 1:**

```powershell
docker run --rm --init -v "${PWD}/spikes:/spikes:ro" rlgym-lab-spikes python3 1-discovery/run_spike.py --python 3.10 --python 3.12
```

**Spike 2** (nothing else running, or the speeds are wrong):

```powershell
docker run --rm --init -v "${PWD}/spikes:/spikes:ro" rlgym-lab-spikes uv run --no-project --python 3.12 --with "rlgym[rl-sim]" --with pyzmq --with msgpack python 2-zmq-step-speed/bench.py
```

**Spike 3**, build then run. The build takes about four minutes and is kept in a Docker volume:

```powershell
docker run --rm --init -v "${PWD}/spikes:/spikes:ro" -v rlgym-lab-spikes-tmp:/tmp rlgym-lab-spikes python3 3-native-federation/build.py
```

```powershell
docker run --rm --init -v "${PWD}/spikes:/spikes:ro" -v rlgym-lab-spikes-tmp:/tmp rlgym-lab-spikes xvfb-run -a python3 3-native-federation/run.py
```

**Spike 4:**

```powershell
docker run --rm --init -v "${PWD}/spikes:/spikes:ro" rlgym-lab-spikes xvfb-run -a uv run --no-project --python 3.12 --with psutil python 4-tauri-python-server/run_spike.py --build
```

Spike 4's self-update. The extra options let the container mount an AppImage:

```powershell
docker run --rm --init --device /dev/fuse --cap-add SYS_ADMIN --security-opt apparmor=unconfined -v "${PWD}/spikes:/spikes:ro" rlgym-lab-spikes xvfb-run -a uv run --no-project --python 3.12 --with psutil python 4-tauri-python-server/update_spike.py --build
```

`docker volume rm rlgym-lab-spikes-tmp` deletes spike 3's build. The accessibility warning (`AT-SPI`) is harmless.

## Limits

- The window opens on a virtual screen: nobody sees it, and there is no graphics card. Problems with a real desktop or GPU driver would not show up here.
- Docker Desktop runs Linux in a virtual machine, so speeds are indicative.
