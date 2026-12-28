"""Second process: receives messages and, optionally, appends the payloads to a file. Throwaway spike code."""

import json
import sys
import time

import msgpack
import zmq


def main() -> None:
    target = sys.argv[1] if len(sys.argv) > 1 else None
    # buffering=0: each record reaches the OS at once, so it survives a crash of this process.
    file = open(target, "wb", buffering=0) if target else None
    pull = zmq.Context().socket(zmq.PULL)
    port = pull.bind_to_random_port("tcp://127.0.0.1")
    print(port, flush=True)
    count = written = gaps = 0
    expected, busy = 0, 0.0
    while True:
        raw = pull.recv()
        start = time.perf_counter()
        message = msgpack.unpackb(raw)
        gaps += message["seq"] != expected
        expected = message["seq"] + 1
        if message["kind"] == "bye":
            break
        count += 1
        if file:
            data = msgpack.packb(message["payload"])
            file.write(data)
            written += len(data)
        busy += time.perf_counter() - start
    if file:
        file.close()
    print(json.dumps({"count": count, "gaps": gaps, "written": written, "busy": busy}), flush=True)


if __name__ == "__main__":
    main()
