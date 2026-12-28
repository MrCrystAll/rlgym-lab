"""Build the shell, the plugin UIs, their wheels, a venv with the server, and the Tauri app.

Throwaway spike code. Needs uv, Node and Rust. Everything is built in the system temp folder,
because pnpm does not work on the exFAT drive that may hold this repo.
``--reuse`` keeps the Angular builds that already succeeded.
"""

import concurrent.futures
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

HERE = Path(__file__).parent.resolve()
WORK = Path(tempfile.gettempdir()).resolve() / "rlgym-lab-spike-3"
PNPM = "pnpm@12.31.0"

# name: (Angular range in package.json, Angular installed, build tools, Native Federation, TypeScript)
SHELL = ("^22.3.0", "22.3.4", "22.3.2", "22.3.3", "~6.0.2")
REMOTES = {
    "same": SHELL,
    "older-minor": ("^22.2.0", "22.2.7", "~22.2.0", "22.2.5", "~6.0.2"),
    "older-minor-pinned": ("22.2.7", "22.2.7", "~22.2.0", "22.2.5", "~6.0.2"),
    "older-major": ("^21.2.0", "21.2.28", "~21.2.0", "21.2.6", "~5.9.0"),
}
ANGULAR = ("common", "compiler", "core", "forms", "platform-browser")

BASE_TSCONFIG = {
    "compileOnSave": False,
    "compilerOptions": {
        "skipLibCheck": True, "isolatedModules": True, "experimentalDecorators": True, "importHelpers": True,
        "target": "ES2022", "module": "preserve", "strict": True, "types": []},
    "angularCompilerOptions": {"strictTemplates": True},
    "include": ["src/**/*.ts"],
}


def run(*args: object, cwd: Path) -> None:
    command = [shutil.which(str(args[0])) or str(args[0]), *map(str, args[1:])]
    env = {**os.environ, "NG_CLI_ANALYTICS": "false", "CI": "1"}
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    if result.returncode:
        raise RuntimeError(f"FAILED in {cwd}: {args}\n{result.stdout[-6000:]}\n{result.stderr[-6000:]}")


def angular_project(folder: Path, name: str, source: Path, versions: tuple, remote: bool) -> None:
    """Write and build one Angular project with Native Federation."""
    if "--reuse" in sys.argv and any(folder.glob("dist/*/browser/remoteEntry.json")):
        return
    wanted, installed, tools, federation, typescript = versions
    old = installed.startswith("21")
    shutil.copytree(source / "src", folder / "src", dirs_exist_ok=True)
    shutil.copytree(HERE / "sdk", folder / "sdk", dirs_exist_ok=True)
    package = {
        "name": name, "version": "0.0.0", "private": True,
        "dependencies": {
            **{f"@angular/{p}": wanted for p in ANGULAR},
            "@spike/sdk": "file:./sdk", "rxjs": "~7.8.0", "tslib": "^2.3.0", "es-module-shims": "^2.8.0"},
        "devDependencies": {
            "@angular-architects/native-federation": federation, "@angular/build": tools, "@angular/cli": tools,
            "@angular/compiler-cli": wanted, "typescript": typescript},
    }
    options = {"cacheExternalArtifacts": False, "target": f"{name}:esbuild:production"}
    if not old:
        options["tsConfig"] = "tsconfig.federation.json"
    workspace = {
        "version": 1, "cli": {"packageManager": "pnpm"},
        "projects": {name: {
            "projectType": "application", "root": "", "sourceRoot": "src", "architect": {
                "build": {"builder": "@angular-architects/native-federation:build", "options": options},
                "esbuild": {
                    "builder": "@angular/build:application",
                    "options": {
                        "outputPath": f"dist/{name}", "index": "src/index.html", "browser": "src/main.ts",
                        "tsConfig": "tsconfig.json", "polyfills": ["es-module-shims"]},
                    "configurations": {"production": {"outputHashing": "all"}}},
            }}},
    }
    exposes = "exposes: { './Panel': './src/app/panel.ts', './mount': './src/app/mount.ts' }," if remote else ""
    skip = ("skip: ['rxjs/ajax', 'rxjs/fetch', 'rxjs/testing', 'rxjs/webSocket', "
            "'@angular/platform-browser/animations', '@angular/platform-browser/animations/async'],")
    # The SDK is a local folder here, so its range has to be given by hand.
    shared = ("{ ...shareAll({ singleton: true, strictVersion: true, requiredVersion: 'auto' }),\n"
              "    '@spike/sdk': { singleton: true, strictVersion: true, requiredVersion: '^0.1.0' } }")
    if old:
        config = ("const { withNativeFederation, shareAll } = require('@angular-architects/native-federation/config');\n"
                  f"module.exports = withNativeFederation({{ name: '{name}', {exposes} {skip}\n"
                  f"  shared: {shared} }});\n")
        (folder / "federation.config.js").write_text(config)
    elif versions != SHELL:  # this version does not have the newer fluent config yet
        (folder / "federation.config.mjs").write_text(
            "import { withNativeFederation, shareAll } from '@angular-architects/native-federation/config';\n"
            f"export default withNativeFederation({{ name: '{name}', {exposes} {skip}\n"
            f"  shared: {shared} }});\n")
    else:
        config = ("import { withNativeFederation, fromPackageJson } from '@angular-architects/native-federation/config';\n"
                  f"export default withNativeFederation({{ name: '{name}', {exposes} {skip}\n"
                  "  shared: fromPackageJson().patch(['@angular/*'], { includeSecondaries: { keepAll: true } }),\n"
                  "  features: { denseChunking: true, denseExternals: true, strictImports: false } });\n")
        (folder / "federation.config.mjs").write_text(config)
    for file, content in {
        "package.json": package, "angular.json": workspace, "tsconfig.json": BASE_TSCONFIG,
        "tsconfig.federation.json": {"extends": "./tsconfig.json", "include": ["src/**/*.d.ts"]},
    }.items():
        (folder / file).write_text(json.dumps(content, indent=2))
    (folder / "pnpm-workspace.yaml").write_text(
        "packages: ['.']\nallowBuilds:\n" + "".join(
            f"  '{p}': false\n" for p in ("@parcel/watcher", "esbuild", "lmdb", "msgpackr-extract"))
        + "overrides:\n" + "".join(f"  '@angular/{p}': {installed}\n" for p in (*ANGULAR, "compiler-cli")))
    run("npx", "-y", PNPM, "install", "--no-frozen-lockfile", cwd=folder)
    run("npx", "-y", PNPM, "exec", "ng", "build", name, cwd=folder)


def plugin(name: str, ui: Path, remote_entry: str, exposed: str) -> Path:
    """Write a plugin package whose wheel contains a prebuilt UI."""
    module = "rlgym_lab_ui_" + name.replace("-", "_")
    folder = WORK / "plugins" / name
    package = folder / "src" / module
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("raise RuntimeError('imported')\n")
    shutil.copytree(ui, package / "ui")
    (package / "rlgym_lab.toml").write_text(
        f'[plugin]\nid = "{name}"\nkind = "module"\nname = "{name}"\n\n[compat]\ncore = ">=0.1,<0.2"\n\n'
        f'[ui]\nremote_entry = "ui/{remote_entry}"\nexposed = "{exposed}"\nplacement = "tab"\ntitle = "{name}"\n')
    (folder / "pyproject.toml").write_text(
        f'[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n\n'
        f'[project]\nname = "{module.replace("_", "-")}"\nversion = "0.0.1"\n\n'
        f'[project.entry-points."rlgym_lab.plugins"]\n{name} = "{module}"\n')
    run("uv", "build", "--wheel", "--out-dir", WORK / "wheels", cwd=folder)
    return folder


def blank_png(size: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = (b"\0" + b"\0\0\0\xff" * size) * size
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def main() -> None:
    start = time.perf_counter()
    for name in ("plugins", "wheels", "venv") + (() if "--reuse" in sys.argv else ("shell", "remotes")):
        shutil.rmtree(WORK / name, ignore_errors=True)
    jobs = [(WORK / "shell", "shell", HERE / "shell", SHELL, False)]
    jobs += [(WORK / "remotes" / n, "remote-" + n, HERE / "remote", v, True) for n, v in REMOTES.items()]
    for job in jobs:
        job[0].mkdir(parents=True, exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda job: angular_project(*job), jobs))
    print(f"UIs built ({time.perf_counter() - start:.0f} s)", flush=True)

    for name in REMOTES:
        plugin(name, WORK / "remotes" / name / "dist" / f"remote-{name}" / "browser", "remoteEntry.json", "./Panel")
    plugin("web-component", HERE / "element", "element.js", "dummy-element")
    venv = WORK / "venv"
    run("uv", "venv", "--python", "3.12", "--no-python-downloads", venv, cwd=WORK)
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    wheels = sorted((WORK / "wheels").glob("*.whl"))
    run("uv", "pip", "install", "--python", python, "fastapi", "uvicorn", *wheels, cwd=WORK)
    for wheel in wheels:
        print(f"  {wheel.name}: {wheel.stat().st_size / 1e6:.2f} MB")

    tauri = WORK / "tauri"
    shutil.copytree(HERE / "tauri", tauri, dirs_exist_ok=True)
    (tauri / "icons").mkdir(exist_ok=True)
    shutil.copy(HERE / "tauri" / "icon.ico", tauri / "icons" / "icon.ico")
    (tauri / "icons" / "icon.png").write_bytes(blank_png(32))  # Tauri wants a PNG on Linux
    run("cargo", "build", cwd=tauri)
    print(f"Done ({time.perf_counter() - start:.0f} s)")


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as error:
        sys.exit(str(error))
