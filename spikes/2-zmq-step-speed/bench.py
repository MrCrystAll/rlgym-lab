"""Size and speed of Rocket League step records over ZMQ. Throwaway spike code. See README.md."""

import argparse
import json
import statistics
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

import msgpack
import zmq

from env import CHANNELS, build_env, collect, rollout

MODES = ("env only", "encode", "send", "send + record")


def message(seq: int, episode: int, t: int, channels: dict) -> bytes:
    return msgpack.packb({
        "v": 0, "kind": "step", "session": "s-1734", "env": 0, "seq": seq, "time": time.time(),
        "payload": {"run": "r-20261220-01", "episode": episode, "t": t, "channels": channels}})


def run(mode: str, team_size: int, steps: int, target: Path) -> float:
    """Run one configuration.

    :return: steps per second, until the consumer has handled the last message.
    """
    env = build_env(team_size)
    consumer = push = None
    if mode.startswith("send"):
        command = [sys.executable, str(Path(__file__).with_name("consumer.py"))]
        consumer = subprocess.Popen(command + ([str(target)] if "record" in mode else []),
                                    stdout=subprocess.PIPE, text=True)
        push = zmq.Context.instance().socket(zmq.PUSH)
        push.connect(f"tcp://127.0.0.1:{int(consumer.stdout.readline())}")
    for _ in rollout(env, 200):  # warm up
        pass
    seq = 0
    start = time.perf_counter()
    for episode, t, context in rollout(env, steps, seed=1):
        if mode != "env only":
            data = message(seq, episode, t, collect(context))
            if push:
                push.send(data)
        seq += 1
    if push:
        push.send(msgpack.packb({"kind": "bye", "seq": seq}))
        result = json.loads(consumer.stdout.readline())
    elapsed = time.perf_counter() - start
    if push:
        push.close()
        consumer.wait()
        assert result["count"] == seq and result["gaps"] == 0, result
        if "record" in mode:
            with open(target, "rb") as file:
                records = sum(1 for _ in msgpack.Unpacker(file))
            assert records == seq and target.stat().st_size == result["written"]
            target.unlink()
    return seq / elapsed


def breakdown(team_size: int, steps: int = 3000) -> None:
    env = build_env(team_size)
    size = dict.fromkeys(CHANNELS, 0)
    collected = dict.fromkeys(CHANNELS, 0.0)
    packed = dict.fromkeys(CHANNELS, 0.0)
    total = unpack = repack = 0.0
    lengths, chunk, count = [], [], 0
    clock = time.perf_counter
    for episode, t, context in rollout(env, steps, seed=2):
        channels = {}
        for name, channel in CHANNELS.items():
            t0 = clock()
            channels[name] = channel(context)
            t1 = clock()
            data = msgpack.packb(channels[name])
            packed[name] += clock() - t1
            collected[name] += t1 - t0
            size[name] += len(data)
        t0 = clock()
        data = message(count, episode, t, channels)
        t1 = clock()
        decoded = msgpack.unpackb(data)
        t2 = clock()
        payload = msgpack.packb(decoded["payload"])
        repack += clock() - t2
        unpack += t2 - t1
        total += t1 - t0
        lengths.append(len(data))
        if count < 1000:
            chunk.append(payload)
        count += 1
    print(f"\n{team_size}v{team_size}: message {statistics.mean(lengths):,.0f} bytes mean, {max(lengths):,} max")
    print(f"  {'channel':24}{'bytes':>8}{'collect us':>12}{'pack us':>10}")
    for name in CHANNELS:
        print(f"  {name:24}{size[name] / count:8,.0f}{collected[name] / count * 1e6:12.1f}{packed[name] / count * 1e6:10.1f}")
    print(f"  {'all channels':24}{sum(size.values()) / count:8,.0f}{sum(collected.values()) / count * 1e6:12.1f}"
          f"{total / count * 1e6:10.1f}  (pack = whole message)")
    print(f"  receiver: unpack {unpack / count * 1e6:.1f} us, repack payload {repack / count * 1e6:.1f} us")
    raw = b"".join(chunk)
    print(f"  1000 records: {len(raw) / 1e6:.2f} MB, zlib level 1: {len(zlib.compress(raw, 1)) / 1e6:.2f} MB")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--steps", type=int, default=2000)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--out", type=Path, default=Path(tempfile.gettempdir()), help="folder of the recording")
    args = parser.parse_args()
    target = args.out / "rlgym-lab-spike-2.msgpack"
    for size in (1, 3):
        breakdown(size)
    rates = {(size, mode): [] for size in (1, 3) for mode in MODES}
    for _ in range(args.repeats):  # interleaved, so a slow moment does not hit a single mode
        for size, mode in rates:
            rates[size, mode].append(run(mode, size, args.steps, target))
    print(f"\nSteps per second, median of {args.repeats} runs of {args.steps} steps (min to max)")
    for (size, mode), values in rates.items():
        base = statistics.median(rates[size, "env only"])
        mid = statistics.median(values)
        print(f"  {size}v{size}  {mode:14}{mid:8,.0f}  ({min(values):,.0f} to {max(values):,.0f})"
              f"  +{(1 / mid - 1 / base) * 1e6:,.0f} us per step, {mid / base:.0%} of env only")


if __name__ == "__main__":
    main()
