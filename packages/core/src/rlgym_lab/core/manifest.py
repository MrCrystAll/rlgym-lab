"""The plugin manifest, ``rlgym_lab.toml``. The format is in ``docs/specs/plugin-manifest.md``."""

import re
import sys
from typing import Annotated, Any, Literal, cast

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from pydantic import AfterValidator, BaseModel, ConfigDict, StrictInt, ValidationError, model_validator
from rlgym_lab.core.capabilities import Capability, check_capability, check_offer

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

MANIFEST = "rlgym_lab.toml"

_ID = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*")
_ENTRY = re.compile(r"[^\W\d]\w*(?:\.[^\W\d]\w*)*:[^\W\d]\w*(?:\.[^\W\d]\w*)*")
_RESERVED = ("settings", "mcp")


class ManifestError(Exception):
    """A manifest that can't be used.

    :param reasons: what is wrong, in words the user can read.
    :type reasons: list[str]
    """

    def __init__(self, reasons: list[str]) -> None:
        super().__init__("; ".join(reasons))
        self.reasons = reasons


def _check_id(value: str) -> str:
    if _ID.fullmatch(value) is None:
        raise ValueError(f'"{value}" may only have lowercase letters and digits, separated by "-", "_" or "."')
    if value == "core" or value.startswith("core."):
        raise ValueError('"core" is reserved for the built-in channels and topics')
    return value


def _check_entry(value: str) -> str:
    if _ENTRY.fullmatch(value) is None:
        raise ValueError(f'"{value}" must look like "package.module:name"')
    return value


def _check_range(value: str) -> str:
    try:
        SpecifierSet(value)
    except InvalidSpecifier:
        raise ValueError(f'"{value}" is not a version range, such as ">=0.1,<0.2"') from None
    return value


def _check_file(value: str) -> str:
    # The server will serve this path, so it must stay inside the package.
    if not value or value.startswith("/") or re.search(r"[\\:]", value) or ".." in value.split("/"):
        raise ValueError(f'"{value}" must be a path inside the package, with "/"')
    return value


PluginId = Annotated[str, AfterValidator(_check_id)]
Entry = Annotated[str, AfterValidator(_check_entry)]
VersionRange = Annotated[str, AfterValidator(_check_range)]
PackageFile = Annotated[str, AfterValidator(_check_file)]
CapabilityName = Annotated[str, AfterValidator(check_capability)]
OfferName = Annotated[str, AfterValidator(check_offer)]


class _Section(BaseModel):
    # Unknown keys are errors: a misspelled "requires" must not be ignored in silence.
    model_config = ConfigDict(extra="forbid", frozen=True)


class PluginSection(_Section):
    """``[plugin]``: what the plugin is. Its version, authors and license come from pip."""

    id: PluginId
    kind: Literal["module", "adapter", "policy_format"]
    name: str = ""
    description: str = ""
    icon: str | None = None
    docs: str | None = None


class CompatSection(_Section):
    """``[compat]``: the versions the plugin works with."""

    core: VersionRange
    schema_: VersionRange | None = None
    sdk: VersionRange | None = None

    model_config = ConfigDict(extra="forbid", frozen=True, alias_generator=lambda name: name.rstrip("_"))


class CapabilitiesSection(_Section):
    """``[capabilities]``: what a module needs."""

    requires: list[CapabilityName] = []
    any_of: list[list[CapabilityName]] = []
    optional: list[CapabilityName] = []


class ProvidesSection(_Section):
    """``[provides]``: what a module offers to the others."""

    topics: list[OfferName] = []
    ui: list[OfferName] = []


class BackendSection(_Section):
    """``[backend]``: the factory for API routes and command handlers."""

    entry: Entry


class ObserverSection(_Section):
    """``[[observers]]``: a class that reads the env or its recordings."""

    id: str
    entry: Entry


class ControllerSection(_Section):
    """``[[controllers]]``: a class that acts on the env, in the sandbox."""

    id: str
    entry: Entry
    stages: list[str] = []


class UiSection(_Section):
    """``[ui]``: the module's interface."""

    remote_entry: PackageFile
    exposed: str
    placement: Literal["tab", "panel"]
    title: str = ""


class AdapterSection(_Section):
    """``[adapter]``: the state an env adapter handles, and what returns its codec."""

    state_type: Entry
    entry: Entry


class ConverterSection(_Section):
    """``[[converters]]``: turns values of one type into plain data."""

    id: str
    version: StrictInt
    type: Entry
    entry: Entry


# Which kind of plugin may use each section. The others are for every kind.
_KINDS = {
    "capabilities": "module",
    "provides": "module",
    "backend": "module",
    "observers": "module",
    "controllers": "module",
    "ui": "module",
    "adapter": "adapter",
    "converters": "adapter",
    "policy_format": "policy_format",
}


class Manifest(_Section):
    """A whole ``rlgym_lab.toml``.

    ``policy_format`` is kept as written: the code that uses it will define its fields.
    """

    plugin: PluginSection
    compat: CompatSection
    capabilities: CapabilitiesSection = CapabilitiesSection()
    provides: ProvidesSection = ProvidesSection()
    backend: BackendSection | None = None
    observers: list[ObserverSection] = []
    controllers: list[ControllerSection] = []
    ui: UiSection | None = None
    adapter: AdapterSection | None = None
    converters: list[ConverterSection] = []
    policy_format: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _check_sections(self) -> "Manifest":
        for section in sorted(self.model_fields_set & _KINDS.keys()):
            if _KINDS[section] != self.plugin.kind:
                raise ValueError(f'[{section}] is for the kind "{_KINDS[section]}", not "{self.plugin.kind}"')
        if self.ui is not None and self.compat.sdk is None:
            raise ValueError('[compat] needs an "sdk" range, because the plugin has a [ui]')
        for label, items in (
            ("observers", self.observers),
            ("controllers", self.controllers),
            ("converters", self.converters),
        ):
            ids = [item.id for item in items]
            if len(set(ids)) != len(ids):
                raise ValueError(f"two [[{label}]] have the same id")
        return self

    @property
    def offers(self) -> list[Capability]:
        """The topics and UI pieces it offers, as capabilities."""
        return [
            Capability.parse(f"{group}.{self.plugin.id}/{name}")
            for group, names in (("topic", self.provides.topics), ("ui", self.provides.ui))
            for name in names
        ]


def parse_manifest(text: str, core_version: str) -> Manifest:
    """Read a manifest and check it.

    The core range comes first: a manifest made for a newer core may have sections this one
    doesn't know, and the version is then the useful thing to report.

    :param text: the content of ``rlgym_lab.toml``.
    :type text: str
    :param core_version: the version of the running core.
    :type core_version: str
    :return: the manifest.
    :rtype: Manifest
    :raises ManifestError: if it is not valid, or made for another version of the core.
    """
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ManifestError([f"{MANIFEST} is not valid TOML: {error}"]) from error

    core_range = _core_range(data)
    if core_range is not None and not core_range.contains(core_version, prereleases=True):
        raise ManifestError([f"needs rlgym-lab {core_range}, but {core_version} is installed"])

    reserved = [name for name in _RESERVED if name in data]
    if reserved:
        raise ManifestError([f"{MANIFEST}: [{name}] is reserved for a later version" for name in reserved])
    try:
        return Manifest.model_validate(data)
    except ValidationError as error:
        raise ManifestError([_describe(item["loc"], item["type"], item["msg"]) for item in error.errors()]) from error


def _core_range(data: dict[str, Any]) -> SpecifierSet | None:
    compat = data.get("compat")
    value = cast(dict[str, Any], compat).get("core") if isinstance(compat, dict) else None
    try:
        return SpecifierSet(value) if isinstance(value, str) else None
    except InvalidSpecifier:
        return None  # reported with the other errors


def _describe(location: tuple[int | str, ...], kind: str, message: str) -> str:
    where = "".join(f"[{part}]" if isinstance(part, int) else f".{part}" for part in location).lstrip(".")
    message = {"missing": "is missing", "extra_forbidden": "is not a known name"}.get(
        kind, message.removeprefix("Value error, ")
    )
    return f"{MANIFEST}: {where}: {message}" if where else f"{MANIFEST}: {message}"
