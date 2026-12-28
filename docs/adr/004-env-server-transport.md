# 004. Env ↔ server transport

- **Status:** Decided
- **Date:** 2026-12-20

## Context

Env processes send a step record every step, and the server sends commands back in sandbox mode. Recordings must not lose steps. Remote training machines are not a priority, but must stay possible.

## Decision

- **ZMQ for sockets, msgpack for encoding.**
    - **Events** (env → server): PUSH / PULL. Unlike PUB / SUB, messages sent before the server connects are not dropped.
    - **Commands** (server → env): DEALER / ROUTER, each command gets a reply.
- Arrays are encoded as dtype + shape + raw bytes.
- **The address is configurable** from the start: no hard-coded `127.0.0.1`.
- Message formats: see the [protocol spec](../specs/protocol.md).

## Alternatives considered

- **gRPC:** heavier tooling and code generation for little gain here.
- **Raw TCP:** we would rebuild what ZMQ already provides.
- **Shared memory:** fastest, but local only and much harder to get right.

## Consequences

The earlier metric server already used ZMQ + msgpack, so this continues an existing pattern. Live mode will need sampling, because sending every step from many env processes is costly.

## Spike result

Validated by spike (2026-12), for the sandbox, on Windows: a Rocket League step with every `core.*` channel is 7.7 kB in 1v1 and 20.7 kB in 3v3. Sending every step runs at about 2,040 steps per second in 1v1 and 740 in 3v3 (3,790 and 1,120 without the lab), with no message lost. Real-time play needs 15. Linux (in Docker) leads to the same conclusion, at about 2,290 and 900. Several envs at once are not tested yet. See [`spikes/2-zmq-step-speed`](https://github.com/MrCrystAll/rlgym-lab/blob/master/spikes/2-zmq-step-speed/README.md).
