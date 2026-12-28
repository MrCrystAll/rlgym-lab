# 011. Recording storage

- **Status:** Decided
- **Date:** 2026-12-20

## Context

There are two kinds of recording: a step-by-step trace of a sandbox session, and many episodes recorded in bulk (like a video). Writing must be safe if the app crashes; reading many episodes must be fast.

## Decision

- **While capturing:** step records are appended as **msgpack chunks**, the same format they arrive in.
- **For many episodes:** chunks are **compacted to Parquet**, one table per channel.
- **One schema** for both: the [trajectory schema](../specs/trajectory-schema.md).
- One folder per run: `run.json`, `episodes/<n>/chunk_*.msgpack`, `compacted/*.parquet`.

## Alternatives considered

- **Parquet only:** awkward to append to step by step, and loses data on a crash.
- **msgpack only:** slow to query across many episodes.
- **HDF5:** heavy dependency, awkward with variable, nested data.

## Consequences

Readers ignore channels and fields they don't know, so every v0.x recording keeps opening.

## Spike result

Validated by spike (2026-12), for the msgpack capture part, on Windows: appending every step to a file in the server process adds almost nothing to the cost of sending it (726 steps per second in 3v3 with recording, 744 without). On Linux (in Docker) the two speeds are also about equal. Uncompressed, one hour of real-time play is about 0.4 GB in 1v1 and 1.1 GB in 3v3. Compaction to Parquet is not tested yet. See [`spikes/2-zmq-step-speed`](https://github.com/MrCrystAll/rlgym-lab/blob/master/spikes/2-zmq-step-speed/README.md).
