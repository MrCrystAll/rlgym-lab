# 018. Value converters

- **Status:** Decided
- **Date:** 2026-12-27

## Context

RLGym leaves the obs, action, engine action and reward types open: a number, an array, a dict or a user's own class. Step records hold plain values only (numbers, bools, strings, numpy arrays, and dicts or lists of those). The state has its codec ([010](010-state-codec.md)), but the other values have nothing: one that isn't plain is stored as `null`, with a warning.

The conversion has to happen in the env process, because the server never sees the original object.

## Decision

- **A converter turns one custom type into plain data.** The core applies it before the `core.*` channels are built, including to values nested in dicts and lists, so the result lands in the usual channel.
- **Two abstract base classes, in the core package:**

  ```python
  class Converter(ABC, Generic[T]):
      @abstractmethod
      def to_plain(self, value: T) -> Plain: ...


  class ReversibleConverter(Converter[T]):
      @abstractmethod
      def from_plain(self, data: Plain) -> T: ...
  ```

- **To plain is required, the reverse is optional.** `Converter` is enough to record and display a value. `ReversibleConverter` also lets a recorded or edited value go back into the env. Features that need the reverse are greyed out with the reason when it is missing ([009](009-capability-model.md)).
- **`to_plain` may return any plain value**, not only a dict. A reward that converts to a number works with the returns processor.
- **Where a converter comes from,** first match wins:
    1. **The session:** the user gives the type and the converter when starting it, next to the env factory. No package needed.
    2. **An env adapter plugin:** a `[[converters]]` section in its manifest, with `id`, `version`, `type` and `entry`. An adapter may contain only converters. The type is a name in the manifest, so discovery still imports nothing ([007](007-plugin-discovery.md)).
    3. **Automatic, for dataclasses:** both directions, when every field is a plain value or another such dataclass.
- **If two installed plugins convert the same type,** neither is used until the user picks one, with a warning.
- **Without a converter,** the value is stored as `null`, and the warning (one per channel) names the type and says how to add one.
- **A converter that raises an error, or returns something that isn't plain,** is turned off with a warning, like a probe ([008](008-probe-api.md)). The env keeps running.
- **The converter's id and version are saved in the recording.** Session and automatic converters use the name of the type as id. When a converter's version changes, old recordings stay viewable, but their values can't be sent back into the env. No migration in v0.

The user changes nothing in how they build their env.

## Alternatives considered

- **Requiring both directions:** most users would write code nothing uses, and some conversions drop information, so they can't be reversed.
- **One class with an optional `from_plain`:** the core would have to guess whether it is implemented, or call it to find out.
- **An observer that converts the value into its own channel:** possible today, but modules that read `core.rewards` or `core.actions` would not see it.
- **A new plugin kind, or a separate base package:** the env adapter already describes one env's types, and the core is already installed in the user's interpreter.
- **Reading the attributes of any object:** guesses, and fails silently. Already rejected for states in [010](010-state-codec.md). Dataclasses are different, because they declare their fields.

## Consequences

- Any RLGym env can be recorded, whatever its types.
- `to_plain` runs every step for every agent, so it must be cheap.
- The two classes become part of the core's public API.
- The state keeps its codec, which does more (schema, validation, migration).
- The test kit checks that `to_plain` returns plain values and, for reversible converters, that converting there and back gives an equivalent value.
- Specs that follow from this: [plugin manifest](../specs/plugin-manifest.md) (`[[converters]]`), [trajectory schema](../specs/trajectory-schema.md) (converters saved with the channel formats, the `null` rule), [protocol](../specs/protocol.md) (`hello` lists the converters, `channels` names the one used, starting a session accepts them) and [capabilities](../specs/capabilities.md) (names for the reversible ones).
