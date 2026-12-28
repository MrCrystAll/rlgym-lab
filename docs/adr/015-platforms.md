# 015. Platforms

- **Status:** Decided
- **Date:** 2026-12-20

## Decision

- **Windows and Linux**, the platforms RLGym-Learn supports.
- **Python 3.10 or newer.**
- **No macOS for now.**

## Consequences

CI runs on Windows and Linux, across Python 3.10 to 3.13. Device input (keyboard, gamepad) is captured in the UI and sent through the control plane, which also avoids Linux's root requirement for the `keyboard` package.
