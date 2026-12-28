# 006. Module UI loading

- **Status:** Decided
- **Date:** 2026-12-20

## Context

Each module can ship a UI. Users install modules with pip, so a module's UI must arrive **prebuilt inside the wheel** and load at runtime: users never run Node. The shell is Angular.

## Decision

- Module UIs are **Native Federation** remotes (`@angular-architects/native-federation`), built by the module author and shipped as static files in the wheel.
- The shell loads them at runtime from the path in the module's manifest (`[ui] remote_entry`).
- A **web-component fallback** is supported, so a module UI can be written without Angular.
- UI placement in v0: `tab` (full page) or `panel` (docked beside another view).

## Alternatives considered

- **webpack Module Federation:** less natural with Angular's current build system.
- **iframes:** isolation is good, but sharing theme, state and widgets is awkward.

## Consequences

Module authors need Node to build their UI. A spike must confirm that a remote loaded from an installed wheel works in the Tauri webview.

## Spike result

Validated by spike (2026-12) on Windows and Linux (WebKitGTK 2.54.5, on a virtual screen), with the same results: an Angular shell in Tauri loads module UIs served from inside installed wheels, shares one Angular instance with them, and keeps a strict CSP (`script-src 'self' blob:`). The web-component fallback works too.

One limit: a module only shares the shell's Angular if its declared range accepts the shell's version. Otherwise (an exact version, or another major) the shell can't create its component. It still works if the module exposes a function that mounts its own small Angular app; it then receives the shell's RxJS streams, but not its signals. Angular module UIs are therefore **required to expose that `mount` function** (see the [plugin manifest spec](../specs/plugin-manifest.md)). See [`spikes/3-native-federation`](https://github.com/MrCrystAll/rlgym-lab/blob/master/spikes/3-native-federation/README.md).
