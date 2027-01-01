# Protocol v0: messages between env, server and UI

Transport decided in [ADR 004](../adr/004-env-server-transport.md) and [ADR 005](../adr/005-server-ui-api.md).

```
Env process  ◀── events → · ← commands (ZMQ) ──▶  Debugger server  ◀── REST + WebSocket ──▶  UI
```

## Connection (env ↔ server)

- **The server listens and the env connects to it**, with two sockets: events (env PUSH → server PULL) and commands (server ROUTER ↔ env DEALER). One server can then handle several envs: the env's number is the routing id of its DEALER socket.
- **Both sockets ask for a password** (ZMQ's PLAIN, user `rlgym-lab`). The server creates it for each session, as 32 random bytes in URL-safe base64, and never writes it to a log. A wrong or missing password is refused before any message is read. See [ADR 019](../adr/019-server-access.md#sockets-of-the-envs).

## Envelope (every env ↔ server message)

`v` protocol version · `kind` · `session` · `env` · `seq` · `time` · `payload`

`seq` starts at 0 and is counted by the sender, separately for the events, the commands and the replies of each env. A gap in the events means that some were lost.

**A message is two ZMQ frames,** each encoded with msgpack: the envelope without its `payload`, then the payload. The recorder can then write the payload's bytes without decoding them. The examples show both as one object.

**Versioning:** every message carries the protocol version, so `hello` already does; a major mismatch is refused with a clear message.

## Events (env → server, PUSH / PULL)

| Kind | Payload |
|---|---|
| `hello` | versions of the core, `rlgym-api` and the adapter, state codec, agents, obs and action space of each agent, `env.*` capabilities, converters available (id, version, type, reversible or not). [Example](data-formats.md#2-hello) |
| `channels` | name + format of each channel; sent before the first step, and again when a new one appears or a [format](observers.md#formats) gets more precise or was wrong. A converted value's format is `converter:<id>@<version>` |
| `episode_start` | run, episode, started by (`reset` / `set_state`), continues from, agents |
| `step` | identity + channels |
| `episode_end` | run, episode, reason, length |
| `agent_joined` / `agent_left` | when the env itself changes its agents |
| `alert` | observer id, step, level, message |
| `probe_disabled` | probe id + error |
| `log`, `bye` | |

A space is sent as the env gives it. One that isn't [plain](observers.md) is `null`, with a warning. Many engines only know their agents after a reset, so the env is reset once before `hello`.

## Commands (server → env, ROUTER / DEALER, each gets a reply)

| Command | Effect |
|---|---|
| `pause`, `resume`, `step` (n steps), `reset` | sandbox flow |
| `set_state` | a jump: new linked episode |
| `alter_state` | a perturbation: same episode |
| `controllers` | enable / disable / reorder the chain |
| `channels` | turn channels on / off |
| `record` | on / off |
| `ping` | |

`set_state` and `alter_state` reply with the state the engine actually applied.

In the envelope of a command, `kind` is its name; the payload holds its arguments.

The reply has the kind `reply` and the payload `{id, ok, result | error}`. `id` is the `seq` of the command, and `error` is `{code, message}`, where `message` is for the user. [Examples](data-formats.md#7-commands-and-replies)

Error codes: `not_allowed_in_mode`, `unknown_agent`, `unknown_controller`, `invalid_state`, `no_actions`, `timeout`.

The server answers `timeout` itself, when the env isn't connected or doesn't reply in time. The env may still carry out the command later; its late reply is ignored.

**Flow control:** sandbox and replay never drop events (the env waits). Live mode, later, drops events and reports how many.

## Starting a sandbox

The user points to an **env factory** (`my_bot.env:build_env`, like RLGym-Learn's build function). The server runs it in a child process with the chosen interpreter.

**Who chooses the actions.** RLGym needs an action for every agent at each step. The user can give an **action function** next to the env factory (`my_bot.env:choose_actions`). It receives the agents and their obs, `{agent: obs}`, and returns `{agent: action}`, in the format the env's action parser expects. Without one, the env can be reset, have its state set and be rendered, but `step` and `resume` answer `no_actions`. Policies will be another way to choose them, in a later phase.

The user can also give **converters** for custom types, as pairs of type and converter (`my_bot.types:MyAction` → `my_bot.convert:ActionConverter`). They win over those from plugins. If two plugins convert the same type, neither is used until the user picks one. See [ADR 018](../adr/018-value-converters.md).

## Starting the server

The app starts the server in the chosen interpreter. The server picks a free port on `127.0.0.1`, creates a secret, and prints one line on stdout once it accepts connections:

```
RLGYM_LAB {"v": 0, "port": 51234, "secret": "q3J…"}
```

- `v` is the version of the server ↔ UI protocol. The app updates itself and the core doesn't, so they can differ: on a major mismatch, the app stops the server and says which one to update.
- `secret` is 32 random bytes in URL-safe base64 without padding (`secrets.token_urlsafe(32)`). It is new at each start and never written to a file or a log.
- Every other line on stdout and stderr is a log. The app never shows or stores the ready line.

The server stops when its stdin closes.

## Server ↔ UI (FastAPI)

### Access

Decided in [ADR 019](../adr/019-server-access.md).

| Connection | How it carries the secret | Without it, or with a wrong one |
|---|---|---|
| REST | header `Authorization: Bearer <secret>` | `401` |
| WebSocket `/ws` | subprotocols `["rlgym-lab.v0", "<secret>"]`; the server answers with `rlgym-lab.v0`, never with the secret | the connection is refused |
| Module UI files, `GET /ui/{id}/…` | not needed | |

- Module routes under `/plugins/{id}/…` are covered too: the server checks before the module's code runs.
- Allowed origins (CORS) are only the app's: `http://tauri.localhost` on Windows, `tauri://localhost` on Linux. The dev server's (`http://localhost:4200`) needs an option when starting the server. CORS preflight requests are answered without the secret, because browsers can't add it to them.
- The server compares secrets in constant time (`secrets.compare_digest`).
- In the UI, only the SDK holds the secret. Modules call their backend through it.

### REST

- `/plugins`, `/context` (provided capabilities)
- `/runs`, `/runs/{id}/episodes`, `/episodes/{id}/steps?from&to&fields`
- `/sessions` (start a sandbox), `/sessions/{id}/commands`
- each module's routes under `/plugins/{id}/…`

### WebSocket `/ws`

- Subscribe to topics: processor outputs (`plugins/<id>/<name>`, and `core/returns` when rewards are numbers), `context`, or raw steps (`session/{id}/steps`) with a field filter.
- `max_hz` keeps only the latest value per window: right for live views, not for exact data. Exact data always comes from REST.
- Large arrays (obs) are not sent over WebSocket.

The REST client is generated from OpenAPI; WebSocket message types are exported as JSON Schema → TypeScript types ([ADR 013](../adr/013-frontend-sdk.md)).

Full examples of every message: [Data formats by example](data-formats.md).
