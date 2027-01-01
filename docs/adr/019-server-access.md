# 019. Access to the local server

- **Status:** Decided
- **Date:** 2026-12-29

## Context

The server listens on a local port and can run the user's code: starting a sandbox imports an env factory. Spike 4 found that nothing stops others from connecting to it. That includes other users of the computer, other programs, and web pages open in a browser: browsers block a page's normal requests to another origin (CORS), but not its WebSockets.

## Decision

- **The server creates a random secret each time it starts**, and gives it only to the app, in the "ready" line it prints.
- **Every REST request and WebSocket connection must carry it.** Otherwise the server refuses, before running any handler.
- **One exception:** the static files of module UIs. The browser loads scripts, styles and images itself, without a way to add the secret. They have their own path, `/ui/{id}/…`, and contain nothing private: they come from installed packages.
- In v0 the server only listens on `127.0.0.1`.
- Message formats: see the [protocol spec](../specs/protocol.md#access).

### Sockets of the envs

Added in 2027-01, once tested.

- **The ZMQ sockets ask for a password too** (ZMQ's PLAIN). The server creates one for each session, and the env needs it to connect.
- **It isn't encrypted**, so it only protects connections within one computer.

## Alternatives considered

- **Checking only the request's origin:** stops web pages, but any other program can send the origin it wants.
- **The secret in the address (`?secret=…`):** simplest, but addresses end up in logs.
- **A cookie:** the app's page and the server have different origins, so it would depend on each webview's rules for third-party cookies.
- **The app creates the secret and passes it as an argument or environment variable:** other programs can read a process's arguments, and child processes inherit its environment.
- **A Unix socket or named pipe instead of a port:** the webview can't connect to one.

## Consequences

- A module's UI must call its backend through the SDK, which adds the secret. A plain `fetch` is refused, and so is an `<img>` that points to a backend route.
- It doesn't protect against a program running as the same user that sets out to attack the app: it could read the app's memory or change its files. Nor against installed plugins, which already run the user's code.
- Remote servers, later, need encryption as well: the secret would otherwise travel in clear. So do remote envs; ZMQ has CURVE for that.

## Test result

Validated while building the sockets (2027-01), on Windows and Linux: on both sockets, ZMQ refuses a wrong or missing password before any message is read, and the env gets a clear error. pyzmq's own class for checking passwords is not used: on Windows it needs tornado, and it writes accepted passwords to its debug log.
