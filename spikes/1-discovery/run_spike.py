"""Build dummy plugins, install them normally and editable, and run discover.py.

Throwaway spike code. Needs uv on PATH. See README.md for the options.
"""

import argparse
import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent.resolve()
WORK = Path(tempfile.gettempdir()).resolve() / "rlgym-lab-spike-1" / "path with spaces"

HATCH = '[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n'
UV = '[build-system]\nrequires = ["uv_build"]\nbuild-backend = "uv_build"\n'
SETUPTOOLS = '[build-system]\nrequires = ["setuptools>=77"]\nbuild-backend = "setuptools.build_meta"\n'
PACKAGE_DATA = '[tool.setuptools.package-data]\n"*" = ["rlgym_lab.toml"]\n'

# case: (import name, source root, build backend, extra pyproject, ships the manifest in the wheel)
CASES = {
    "hatch-src": ("dummy_hatch_src", "src", HATCH, "", True),
    "uv-src": ("dummy_uv_src", "src", UV, "", True),
    "setuptools-src": ("dummy_st_src", "src", SETUPTOOLS, PACKAGE_DATA, True),
    "setuptools-flat": ("dummy_st_flat", ".", SETUPTOOLS, PACKAGE_DATA, True),
    "hatch-namespace": ("rlgym_lab.dummy_hatch", "src", HATCH,
                        '[tool.hatch.build.targets.wheel]\npackages = ["src/rlgym_lab"]\n', True),
    "setuptools-flat-namespace": ("rlgym_lab.dummy_st", ".", SETUPTOOLS,
                                  PACKAGE_DATA + '[tool.setuptools.packages.find]\ninclude = ["rlgym_lab*"]\n', True),
    # The author forgot package-data, which setuptools needs for .toml files.
    "setuptools-forgotten": ("dummy_st_forgot", "src", SETUPTOOLS, "", False),
}


def run(*args: object, check: bool = True) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "PYTHONPATH")}
    result = subprocess.run([str(a) for a in args], capture_output=True, text=True, env=env, cwd=WORK)
    if check and result.returncode:
        raise RuntimeError(f"FAILED: {args}\n{result.stdout}\n{result.stderr}")
    return result


def write_plugin(folder: Path, case: str, spec: tuple) -> Path:
    module, root, build, extra, _ = spec
    package = folder / root / module.replace(".", "/")
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(f'raise RuntimeError("TRIPWIRE: {module} was imported")\n')
    (package / "rlgym_lab.toml").write_text(
        f'[plugin]\nid = "{case}"\nkind = "module"\nname = "Dummy"\n\n[compat]\ncore = ">=0.1,<0.2"\n')
    (folder / "pyproject.toml").write_text(
        f'[project]\nname = "{module.replace(".", "-").replace("_", "-")}"\nversion = "0.0.1"\n'
        f'requires-python = ">=3.10"\n\n[project.entry-points."rlgym_lab.plugins"]\n{case} = "{module}"\n\n'
        f'{build}\n{extra}')
    return folder


def make_venv(name: str, python: str) -> Path:
    venv = WORK / name
    run("uv", "venv", "--python", python, "--no-python-downloads", "--seed", venv)
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def install(exe: Path, installer: str, paths: list[Path], editable: bool, config: str | None = None) -> None:
    command = ["uv", "pip", "install", "--python", exe] if installer == "uv" else [exe, "-m", "pip", "install", "-q"]
    if config:
        command += ["--config-settings" if installer == "pip" else "--config-setting", f"editable_mode={config}"]
    for path in paths:
        command += ["-e", path] if editable else [path]
    run(*command)


def check(exe: Path, label: str, cases: dict, editable: bool) -> tuple[bool, str]:
    report = json.loads(run(exe, HERE / "discover.py").stdout)
    rows = {r["name"]: r for r in report["plugins"]}
    ok = not report["imported"] and set(rows) == set(cases)
    lines = [f"\n{label} (Python {report['python']}), imported: {report['imported'] or 'none'}"]
    for case, spec in cases.items():
        row = rows.get(case)
        if row is None:
            lines.append(f"  {case:27} NOT LISTED")
            continue
        expected = case if (spec[4] or editable) else None
        good = row["finders"]["id"] == expected
        # The control: the tripwire must really fire when the package is imported.
        control = run(exe, "-c", f"import {spec[0]}", check=False)
        armed = "TRIPWIRE" in control.stderr
        ok &= good and armed
        lines.append(f"  {case:27} files={'found' if row['files']['id'] else 'MISSING':8}"
              f"finders={'found' if row['finders']['id'] else 'MISSING':8}"
              f"{'as expected' if good else 'UNEXPECTED'}{'' if armed else '  TRIPWIRE NOT ARMED'}")
    return ok, "\n".join(lines)


def job(label: str, python: str, installer: str, editable: bool, mode: str | None) -> tuple[bool | None, str]:
    """Run one configuration on its own copies of the plugins, so jobs can run in parallel."""
    cases = {c: s for c, s in CASES.items() if mode is None or (c.startswith("setuptools") and s[4])}
    folders = [write_plugin(WORK / "plugins" / label / c, c, s) for c, s in cases.items()]
    exe = make_venv(label, python)
    try:
        if python == "3.10":  # no tomllib yet
            run("uv", "pip", "install", "--python", exe, "tomli")
        install(exe, installer, folders, editable, mode)
    except RuntimeError as error:
        if mode == "strict" and "does not seem to support either symlinks or hard links" in str(error):
            return None, f"\n{label}: SKIPPED, setuptools needs symlinks or hard links on this drive (use --work)"
        raise
    return check(exe, label, cases, editable)


def timing(python: str) -> None:
    count = 20
    folders = [write_plugin(WORK / "many" / f"p{i}", f"many-{i}", (f"many_{i}", "src", HATCH, "", True))
               for i in range(count)]
    for editable in (False, True):
        exe = make_venv(f"many-{'editable' if editable else 'normal'}", python)
        install(exe, "uv", folders, editable)
        reports = [json.loads(run(exe, HERE / "discover.py").stdout) for _ in range(10)]
        assert all(len(r["plugins"]) == count and all(p["finders"]["id"] for p in r["plugins"]) for r in reports)
        totals = sorted(r["list_ms"] + sum(p["finders"]["ms"] for p in r["plugins"]) for r in reports)
        print(f"  {count} plugins, {'editable' if editable else 'normal':8}: "
              f"median {totals[5]:.1f} ms, max {totals[-1]:.1f} ms (10 fresh processes)")


def main() -> None:
    global WORK
    parser = argparse.ArgumentParser()
    parser.add_argument("--python", action="append", help="version to test, repeatable (default 3.12)")
    parser.add_argument("--work", type=Path, help="where to put plugins and venvs (default: the system temp folder)")
    parser.add_argument("--only", default="", help="run only configurations containing this text, no timing")
    args = parser.parse_args()
    if args.work:
        WORK = args.work.resolve() / "rlgym-lab-spike-1" / "path with spaces"
    pythons = args.python or ["3.12"]
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)

    jobs = []
    for python in pythons:
        for installer in ("uv", "pip"):
            jobs += [(f"{python}-{installer}-normal", python, installer, False, None),
                     (f"{python}-{installer}-editable", python, installer, True, None)]
        jobs += [(f"{python}-setuptools-{mode}", python, "uv", True, mode) for mode in ("strict", "compat")]
    jobs = [j for j in jobs if args.only in j[0]]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda j: job(*j), jobs))
    for _, text in results:
        print(text)
    if not args.only:  # alone, once the parallel jobs are done
        print("\nTiming (list entry points + find + parse)")
        timing(pythons[0])
    failed = any(ok is False for ok, _ in results)
    skipped = sum(ok is None for ok, _ in results)
    print(f"\nRESULT: {'FAIL' if failed else 'PASS'} ({len(results)} configurations, {skipped} skipped)")
    sys.exit(failed)


if __name__ == "__main__":
    main()
