"""Find every plugin's ``rlgym_lab.toml`` without importing the plugin.

Throwaway spike code. Runs inside the interpreter that has the plugins installed
and prints a JSON report. Standard library only (needs tomllib, so Python 3.11+).
"""

import json
import sys
import time
from importlib.metadata import EntryPoint, entry_points
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

GROUP = "rlgym_lab.plugins"
MANIFEST = "rlgym_lab.toml"


def via_files(ep: EntryPoint) -> Path | None:
    """Strategy A: look the manifest up in the distribution's RECORD.

    :param ep: the plugin's entry point; its value is the package name.
    :type ep: EntryPoint
    :return: path of the manifest, or None if RECORD does not list it.
    :rtype: Path | None
    """
    wanted = f"{ep.module.replace('.', '/')}/{MANIFEST}"
    for file in ep.dist.files or []:
        if file.as_posix() == wanted:
            path = Path(file.locate())
            return path if path.is_file() else None
    return None


def via_finders(ep: EntryPoint) -> Path | None:
    """Strategy B: ask the import system where the package is, without loading it.

    ``importlib.util.find_spec("a.b")`` imports ``a``, so walk the parts by hand.

    :param ep: the plugin's entry point; its value is the package name.
    :type ep: EntryPoint
    :return: path of the manifest, or None if it cannot be found.
    :rtype: Path | None
    """
    search, name = None, ""
    for part in ep.module.split("."):
        name = f"{name}.{part}" if name else part
        for finder in sys.meta_path:
            find = getattr(finder, "find_spec", None)
            spec = find(name, search) if find else None
            if spec is not None:
                break
        else:
            return None
        if spec.submodule_search_locations is None:
            return None  # a plain module, not a package
        search = list(spec.submodule_search_locations)
    for folder in search:
        path = Path(folder) / MANIFEST
        if path.is_file():
            return path
    return None


def main() -> None:
    start = time.perf_counter()
    eps = list(entry_points(group=GROUP))
    listed = time.perf_counter()
    plugins = []
    for ep in eps:
        row = {"name": ep.name, "module": ep.module, "version": ep.dist.version}
        for label, strategy in (("files", via_files), ("finders", via_finders)):
            t0 = time.perf_counter()
            path = strategy(ep)
            row[label] = {
                "path": str(path) if path else None,
                "id": tomllib.loads(path.read_text("utf-8"))["plugin"]["id"] if path else None,
                "ms": (time.perf_counter() - t0) * 1000,
            }
        plugins.append(row)
    # Any plugin package in sys.modules means something was imported.
    imported = [ep.module for ep in eps if ep.module in sys.modules]
    print(json.dumps({
        "python": sys.version.split()[0],
        "list_ms": (listed - start) * 1000,
        "plugins": plugins,
        "imported": imported,
    }))


if __name__ == "__main__":
    main()
