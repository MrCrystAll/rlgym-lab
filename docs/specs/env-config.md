# Env config v0

Knowing and rebuilding what produced a recording. Part of the Run in the [trajectory schema](trajectory-schema.md).

RLGym components don't expose their constructor parameters, so rlgym-lab doesn't rebuild envs from parameters. It **rebuilds them by calling the same factory, with the same code**.

## Recorded in every Run

- **Env factory:** the reference (`my_bot.env:build_env`) and its arguments, if any. Under RLGym-Learn: the build function given to the `LearningCoordinator`.
- **Each component:** its class (`rlgym.rocket_league.reward_functions.TouchReward`), the package and version it comes from (pip metadata), and its `repr()` as a best-effort hint.
- **`config`:** RLGym's own convention.
    - Always recorded for the **transition engine**, which the RLGym standard defines.
    - Recorded for any other component that has a `config` which is a **dict of plain values**. Anything else named `config` is skipped with a warning.
    - Reading `config` is for the recording; writing it stays a controller's job (`on_engine_config`).
- **Code version:** the git commit of the user's project + a dirty flag.

## Rebuilding

Used to replay a recording into a sandbox, and to rebuild obs for state-only recordings.

1. The app calls the recorded factory again.
2. It compares packages, commit and component classes with the recording.
3. A mismatch gives a warning ("reward function changed since this recording"), but the user can continue.

## Future-proof

Readers ignore unknown fields, so richer parameters or a smarter rebuild can be added later without breaking any recording.
