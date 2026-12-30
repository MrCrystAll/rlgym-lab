"""Finds the installed plugins without importing them (ADR 007)."""

import re
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from email.utils import getaddresses
from importlib.metadata import Distribution, EntryPoint, entry_points, version
from pathlib import Path
from typing import Literal

from rlgym_lab.core.capabilities import Capability
from rlgym_lab.core.manifest import MANIFEST, Manifest, ManifestError, parse_manifest

GROUP = "rlgym_lab.plugins"
CHANNELS = "rlgym-lab-channels"  # the only one allowed to provide core.* channels

_PACKAGE = re.compile(r"[^\W\d]\w*(?:\.[^\W\d]\w*)*")


@dataclass
class Plugin:
    """An installed plugin.

    :param id: its id, from the entry point.
    :param package: the import name of its package.
    :param distribution: the name it is installed under with pip.
    :param version: its version, from pip.
    :param authors: its authors, from pip.
    :param license: its license, from pip.
    :param folder: the folder of its manifest, or None if the manifest wasn't found.
    :param manifest: its manifest, or None if it can't be used.
    :param reasons: why it can't be used. Empty when it can.
    """

    id: str
    package: str
    distribution: str
    version: str
    authors: list[str] = field(default_factory=list[str])
    license: str | None = None
    folder: Path | None = None
    manifest: Manifest | None = None
    reasons: list[str] = field(default_factory=list[str])

    @property
    def status(self) -> Literal["installed", "incompatible"]:
        """``incompatible`` as soon as there is a reason."""
        return "incompatible" if self.reasons else "installed"


def discover_plugins() -> list[Plugin]:
    """List every installed plugin, and say which ones can't be used and why.

    No plugin is imported. A broken plugin is listed with its reasons, and never stops the others.

    :return: the plugins, sorted by id.
    :rtype: list[Plugin]
    """
    core_version = version("rlgym-lab")
    plugins = [_read_plugin(entry_point, core_version) for entry_point in entry_points(group=GROUP)]
    plugins.sort(key=lambda plugin: (plugin.id, plugin.distribution))
    _check_duplicates(plugins)
    _check_dependencies(plugins)
    return plugins


def _read_plugin(entry_point: EntryPoint, core_version: str) -> Plugin:
    plugin = Plugin(entry_point.name, entry_point.value, "", "")
    if entry_point.dist is not None:
        _read_metadata(plugin, entry_point.dist)
    if _PACKAGE.fullmatch(plugin.package) is None:
        plugin.reasons.append(f'its entry point must be a package name, not "{plugin.package}"')
        return plugin
    path = _find_manifest(plugin.package)
    if path is None:
        plugin.reasons.append(f"{MANIFEST} was not found in the package {plugin.package}")
        return plugin
    plugin.folder = path.parent
    try:
        manifest = parse_manifest(path.read_text("utf-8"), core_version)
    except (OSError, UnicodeDecodeError) as error:
        plugin.reasons.append(f"{MANIFEST} can't be read: {error}")
    except ManifestError as error:
        plugin.reasons.extend(error.reasons)
    else:
        plugin.manifest = manifest
        if manifest.plugin.id != plugin.id:
            plugin.reasons.append(
                f'its id is "{manifest.plugin.id}" in {MANIFEST} but "{plugin.id}" in its entry point'
            )
        reserved = [observer.id for observer in manifest.observers if observer.id.startswith("core.")]
        if reserved and plugin.distribution != CHANNELS:
            plugin.reasons.append(f"only {CHANNELS} can have the observers {', '.join(reserved)}")
    return plugin


def _read_metadata(plugin: Plugin, distribution: Distribution) -> None:
    metadata = distribution.metadata
    plugin.distribution = metadata["Name"] or ""
    plugin.version = distribution.version
    addresses = getaddresses(metadata.get_all("Author-email") or [])
    plugin.authors = [*(metadata.get_all("Author") or []), *(name or address for name, address in addresses)]
    # The older License field sometimes holds the whole text.
    license_text = metadata.get_all("License-Expression") or metadata.get_all("License") or [""]
    plugin.license = license_text[0].strip().partition("\n")[0] or None


def _find_manifest(package: str) -> Path | None:
    """Ask the import system where a package is, without loading it.

    ``importlib.util.find_spec("a.b")`` would import ``a``, so the parts are walked by hand. The
    file list of ``importlib.metadata`` isn't enough: it lacks the manifest in editable installs.
    """
    search: list[str] | None = None
    name = ""
    for part in package.split("."):
        name = f"{name}.{part}" if name else part
        locations = _find_package(name, search)
        if locations is None:
            return None
        search = list(locations)
    for folder in search or []:
        path = Path(folder) / MANIFEST
        if path.is_file():
            return path
    return None


def _find_package(name: str, search: Sequence[str] | None) -> Iterable[str] | None:
    for finder in sys.meta_path:
        # Finders without find_spec are allowed by Python, whatever the type says.
        find_spec = getattr(finder, "find_spec", None)
        spec = find_spec(name, search) if find_spec is not None else None
        if spec is not None:
            return spec.submodule_search_locations  # None for a plain module
    return None


def _check_duplicates(plugins: list[Plugin]) -> None:
    counts = Counter(plugin.id for plugin in plugins)
    for plugin in plugins:
        if counts[plugin.id] > 1:
            others = [p.distribution for p in plugins if p.id == plugin.id and p is not plugin]
            plugin.reasons.append(f'the id "{plugin.id}" is also used by {", ".join(others)}')


def _check_dependencies(plugins: list[Plugin]) -> None:
    by_id = {plugin.id: plugin for plugin in plugins}
    _check_required(plugins, by_id)
    # Every cycle is found before any plugin is refused, so each of its plugins gets the reason.
    cycles = [(plugin, _find_cycle(plugin, by_id)) for plugin in plugins if not plugin.reasons]
    for plugin, cycle in cycles:
        if cycle:
            plugin.reasons.append(f"plugins depend on each other in a loop: {' → '.join(cycle)}")
    _check_required(plugins, by_id)


def _check_required(plugins: list[Plugin], by_id: dict[str, Plugin]) -> None:
    changed = True
    while changed:  # refusing a plugin can leave others without what they need
        changed = False
        for plugin in plugins:
            if plugin.manifest is None or plugin.reasons:
                continue
            needs = plugin.manifest.capabilities
            problems = [_problem(name, by_id) for name in needs.requires]
            for group in needs.any_of:
                missing = [_problem(name, by_id) for name in group]
                if group and all(missing):
                    problems.append(" or ".join(problem for problem in missing if problem))
            plugin.reasons.extend(problem for problem in problems if problem)
            changed = changed or bool(plugin.reasons)


def _problem(name: str, by_id: dict[str, Plugin]) -> str | None:
    """Why a needed capability can't be provided by the installed plugins, or None.

    Only topics and UI pieces are checked: the others depend on the open env or recording.
    """
    needed = Capability.parse(name)
    # Topics under "core/" come from the built-in channels, not from a plugin called "core".
    if needed.provider is None or needed.provider == "core":
        return None
    provider = by_id.get(needed.provider)
    if provider is None:
        return f'needs {needed}, but the plugin "{needed.provider}" is not installed'
    if provider.manifest is None or provider.reasons:
        return f'needs {needed}, but the plugin "{needed.provider}" is incompatible'
    if not any(needed.accepts(offer) for offer in provider.manifest.offers):
        return f'needs {needed}, but the installed version of "{needed.provider}" doesn\'t provide it'
    return None


def _find_cycle(start: Plugin, by_id: dict[str, Plugin]) -> list[str] | None:
    """The shortest way from a plugin back to itself, or None."""
    paths = [[start.id]]
    seen: set[str] = set()
    while paths:
        path = paths.pop(0)
        for provider in _providers(by_id[path[-1]], by_id):
            if provider == start.id:
                return [*path, provider]
            if provider not in seen:
                seen.add(provider)
                paths.append([*path, provider])
    return None


def _providers(plugin: Plugin, by_id: dict[str, Plugin]) -> list[str]:
    """The usable plugins it takes topics or UI pieces from, optional ones included."""
    if plugin.manifest is None:
        return []
    needs = plugin.manifest.capabilities
    names = [*needs.requires, *(name for group in needs.any_of for name in group), *needs.optional]
    providers = [Capability.parse(name).provider for name in names if _problem(name, by_id) is None]
    return [provider for provider in providers if provider is not None and provider in by_id]
