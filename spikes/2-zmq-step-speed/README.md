# Spike 2: step size and speed over ZMQ

Tests [ADR 004](../../docs/adr/004-env-server-transport.md) (ZMQ + msgpack) and [ADR 011](../../docs/adr/011-recording-storage.md) (append msgpack while capturing): how big is a Rocket League step with every `core.*` channel, and how much does sending and recording it slow the env?

**Result (2026-12-27, Windows 10, Ryzen 5 4600H, Python 3.12.16): both decisions hold for the sandbox.** With every channel on and recording, 3v3 runs at 726 steps per second. Real-time play needs 15 (120 ticks per second, 8 ticks per step). For bulk recording the cost is noticeable: 35% slower in 3v3, 47% in 1v1.

## Run

Needs `uv`; downloads the packages from PyPI. Takes about a minute and a half. Close other heavy programs first.

```powershell
uv run --no-project --python 3.12 --with "rlgym[rl-sim]" --with pyzmq --with msgpack python spikes/2-zmq-step-speed/bench.py
```

On Linux, see [`spikes/linux`](../linux/README.md).

`--steps` and `--repeats` change the length, `--out <folder>` where the recording is written (default: the system temp folder).

## What it does

- `env.py`: a RocketSim env (8 ticks per step, default obs padded to 3v3, random actions) and one collector per channel, laid out like the specs. `core.control` is filled as if a human drove one agent. Reward components are 16 made-up values per agent.
- `consumer.py`: the second process. It unpacks every message and, when recording, repacks the payload and appends it to a file, unbuffered.
- `bench.py`: measures. Each send run checks that no message is missing, and each recording is read back and counted.

## Speed

Steps per second, median of 5 runs of 2,000 steps (min to max), counted until the second process has handled the last message:

| | 1v1 | 3v3 |
|---|---|---|
| Env only | 3,787 (3,514 to 3,877) | 1,119 (1,098 to 1,204) |
| + collect and encode | 2,373 (2,122 to 2,548) | 835 (811 to 858) |
| + send | 2,038 (1,955 to 2,173) | 744 (707 to 769) |
| + record | 1,998 (1,848 to 2,188) | 726 (682 to 760) |

Recording costs almost nothing on top of sending, because it happens in the other process. The ranges of the last two rows overlap.

### Linux

Same machine, in Docker (2026-12-28, Python 3.12.16), so inside a virtual machine:

| | 1v1 | 3v3 |
|---|---|---|
| Env only | 4,519 (4,509 to 4,575) | 1,364 (1,360 to 1,376) |
| + collect and encode | 2,877 (2,849 to 2,927) | 994 (984 to 1,006) |
| + send | 2,289 (2,250 to 2,335) | 899 (881 to 913) |
| + record | 2,309 (2,272 to 2,345) | 886 (852 to 903) |

The conclusions are the same as on Windows. Messages are larger, 8,445 bytes in 1v1 and 22,531 in 3v3, because of finding 7.

## Size and encode time

Measured on Windows.

| Channel | 1v1 bytes | 3v3 bytes | 3v3 collect (µs) | 3v3 pack (µs) |
|---|---|---|---|---|
| `core.state` | 1,777 | 4,393 | 134.6 | 31.0 |
| `core.obs` | 2,835 | 8,487 | 22.2 | 6.1 |
| `core.actions` | 699 | 2,081 | 37.6 | 9.3 |
| `core.rewards` | 43 | 111 | 0.4 | 1.8 |
| `core.done` | 73 | 201 | 1.9 | 2.9 |
| `core.reward_components` | 813 | 2,422 | 0.7 | 10.4 |
| `core.shared_info` | 875 | 2,484 | 23.7 | 10.7 |
| `core.control` | 349 | 349 | 5.0 | 2.6 |
| **Whole message** | **7,678** | **20,743** | **226** | **61** |

In 1v1, the whole message takes 103 µs to collect and 27 µs to pack.

- **Disk:** at real-time speed, one hour is about 0.4 GB in 1v1 and 1.1 GB in 3v3. At full speed, 3v3 writes about 15 MB per second.
- **Compression:** zlib at its fastest level shrinks 1,000 records 8 to 10 times. Padded obs help a lot here, so expect less with other obs.
- **Receiver, 3v3:** 106 µs to unpack a message, 63 µs to repack its payload.

## Findings for the real implementation

1. **Collecting costs more than msgpack.** The biggest part is converting each rotation matrix to a quaternion with RLGym's helper: about 15 µs each, 7 per step in 3v3.
2. **Quaternions are not bit-exact.** Matrix to quaternion and back differs by up to 3e-7, which is float32 rounding. ADR 010 says rotations are "stored exactly".
3. **Saving the payload "as it is" needs an unpack and a repack**, because it is nested in the envelope. Sending the envelope and the payload as two ZMQ frames would let the recorder write the bytes directly.
4. **`core.shared_info` repeats `core.reward_components`**, since `shared_info["Rewards"]` is part of it: about 12% of the 3v3 message.
5. **Obs, action, engine action and reward formats depend on the env**, so sizes do too. RLGym leaves these types open: an array, a dict or something else. This env gives `[8, 8]` engine actions (one row per tick, from `RepeatAction`) and `float64` obs (from `DefaultObs`), where the data formats example shows `[8]` and `float32`. Both are valid; the `channels` event announces the actual format. Only array obs, array actions and number rewards were measured here.
6. **exFAT is slow for unbuffered writes:** about 165 µs per 3v3 record on the exFAT `D:` drive, against 17 µs on the NTFS `C:` drive. Still far from a limit in the sandbox.
7. **The same env gives different number types on Windows and Linux.** RLGym's default action table uses numpy's default integer. With numpy 1.26 that is `int32` on Windows and `int64` on Linux, for the same package versions. So a recording's `dtype` must always be read from the recording, never assumed from the env.

## Not covered

- Linux outside a virtual machine.
- The core's own wrapper around the env's components, a policy choosing the actions, and real reward functions.
- Several envs sending to one server (live mode).
