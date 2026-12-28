# 014. Versioning

- **Status:** Decided
- **Date:** 2026-12-20

## Context

rlgym-lab ships an app, many packages and a data format. They change at different speeds, and recordings stay on disk much longer than any release.

## Decision

Three independent version lines:

1. **The app** (Tauri + Angular shell): its own version, self-updating ([016](016-docs-and-releases.md)).
2. **Each Python and npm package** (core, SDK, adapters, plugins): semver, each on its own. A plugin's manifest declares the core range (and SDK range, if it has a UI) it works with.
3. **The trajectory schema:** versioned separately, so a recording from schema v1 still opens after the app has moved on.

## Alternatives considered

- **All packages in lockstep:** every fix in one plugin would force a release of everything.

## Consequences

The compatibility test kit checks plugins against core versions, and recordings against schema versions.
