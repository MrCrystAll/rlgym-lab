import sys
from collections.abc import Callable
from importlib.machinery import ModuleSpec
from pathlib import Path

import pytest
from rlgym_lab.core.discovery import Plugin, discover_plugins

COMPAT = '[compat]\ncore = ">=0.0.1"\n'
Install = Callable[..., Path]


def manifest(id: str, rest: str = "") -> str:
    return f'[plugin]\nid = "{id}"\nkind = "module"\n{COMPAT}{rest}'


def needs(id: str, *names: str, key: str = "requires", offers: str = "") -> str:
    rest = f"[capabilities]\n{key} = {[*names]}\n[provides]\nui = [{offers}]\n"
    return manifest(id, rest)


@pytest.fixture
def install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Install:
    """Lay plugins out as pip does. Importing one raises an error."""
    site = tmp_path / "site packages"
    site.mkdir()
    monkeypatch.setattr(sys, "path", [str(site), *sys.path])

    def install(id: str, text: str | None, package: str = "", dist: str = "", root: Path = site) -> Path:
        package, dist = package or f"dummy_{id}", dist or f"dist-{id}"
        folder = root / package.partition(":")[0].replace(".", "/")
        folder.mkdir(parents=True)
        (folder / "__init__.py").write_text("raise RuntimeError('a plugin was imported')")
        if text is not None:
            (folder / "rlgym_lab.toml").write_text(text, "utf-8")
        info = site / f"{dist.replace('-', '_')}-1.2.dist-info"
        info.mkdir()
        (info / "METADATA").write_text(
            f"Metadata-Version: 2.4\nName: {dist}\nVersion: 1.2\nLicense-Expression: MIT\n"
            "Author: Ann\nAuthor-email: Bob <bob@example.com>, eve@example.com\n"
        )
        (info / "entry_points.txt").write_text(f"[rlgym_lab.plugins]\n{id} = {package}\n")
        return folder

    return install


def discover() -> dict[str, Plugin]:
    # Other plugins can be installed in the test environment, such as the built-in channels.
    return {plugin.id: plugin for plugin in discover_plugins() if plugin.distribution.startswith("dist-")}


def test_built_in_channels_are_found() -> None:
    (channels,) = [plugin for plugin in discover_plugins() if plugin.id == "channels"]
    assert channels.status == "installed", channels.reasons
    assert channels.distribution == "rlgym-lab-channels"


def test_plugin_is_read_without_importing_it(install: Install) -> None:
    folder = install("a", manifest("a"))
    plugin = discover()["a"]
    assert (plugin.status, plugin.reasons, plugin.folder) == ("installed", [], folder)
    assert (plugin.distribution, plugin.version, plugin.license) == ("dist-a", "1.2", "MIT")
    assert plugin.authors == ["Ann", "Bob", "eve@example.com"]
    assert "dummy_a" not in sys.modules


def test_nested_package_does_not_import_its_parent(install: Install) -> None:
    install("outer", manifest("outer"), package="dummy_outer")
    install("a", manifest("a"), package="dummy_outer.inner")
    assert discover()["a"].status == "installed"
    assert "dummy_outer" not in sys.modules


def test_editable_install_with_an_import_finder(
    install: Install, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # setuptools adds a finder like this one. The source folder is not in sys.path.
    folder = install("a", manifest("a"), root=tmp_path / "source")

    class Finder:
        @staticmethod
        def find_spec(name: str, path: object = None, target: object = None) -> ModuleSpec | None:
            if name != "dummy_a":
                return None
            spec = ModuleSpec(name, None, is_package=True)
            spec.submodule_search_locations = [str(folder)]
            return spec

    monkeypatch.setattr(sys, "meta_path", [*sys.meta_path, Finder])
    assert discover()["a"].folder == folder


def test_broken_plugins_are_listed_and_do_not_stop_the_others(install: Install) -> None:
    install("forgotten", None)
    install("invalid", "[plugin")
    install("renamed", manifest("other"))
    install("object", manifest("object"), package="dummy_object:Thing")
    install("old", manifest("old").replace(">=0.0.1", "<0.0.1"))
    install("binary", "").joinpath("rlgym_lab.toml").write_bytes(b"\xff\xfe")
    install("channel", manifest("channel", '[[observers]]\nid = "core.state"\nentry = "a:X"'))
    install("good", manifest("good"))
    plugins = discover()
    expected = {
        "forgotten": "was not found",
        "invalid": "not valid TOML",
        "renamed": 'id is "other"',
        "object": "must be a package name",
        "old": "needs rlgym-lab <0.0.1",
        "binary": "can't be read",
        "channel": "only rlgym-lab-channels",
    }
    for id, reason in expected.items():
        assert plugins[id].status == "incompatible"
        assert reason in plugins[id].reasons[0]
    assert plugins["good"].status == "installed"


def test_same_id_twice_refuses_both(install: Install) -> None:
    install("a", manifest("a"), package="dummy_1", dist="first")
    install("a", manifest("a"), package="dummy_2", dist="second")
    found = [plugin.reasons for plugin in discover_plugins() if plugin.id == "a"]
    assert found == [['the id "a" is also used by second'], ['the id "a" is also used by first']]


def test_required_plugins(install: Install) -> None:
    install("editor", needs("editor", offers='"editor@1"'))
    install("fine", needs("fine", "ui.editor/editor@1", "ui.editor/editor", "mode.live", "topic.core/returns"))
    install("newer", needs("newer", "ui.editor/editor@2"))
    install("absent", needs("absent", "topic.nowhere/live"))
    install("dependent", needs("dependent", "ui.absent/x"))
    install("relaxed", needs("relaxed", "topic.nowhere/live", key="optional"))
    install("either", manifest("either", '[capabilities]\nany_of = [["topic.nowhere/live", "ui.editor/editor"]]'))
    install("neither", manifest("neither", '[capabilities]\nany_of = [["topic.nowhere/live", "ui.newer/x"]]'))
    plugins = discover()
    assert [id for id, plugin in plugins.items() if plugin.status == "installed"] == [
        "editor",
        "either",
        "fine",
        "relaxed",
    ]
    assert "doesn't provide it" in plugins["newer"].reasons[0]
    assert '"nowhere" is not installed' in plugins["absent"].reasons[0]
    assert '"absent" is incompatible' in plugins["dependent"].reasons[0]
    assert " or " in plugins["neither"].reasons[0]


def test_cycles_are_refused(install: Install) -> None:
    install("a", needs("a", "ui.b/x", offers='"x"'))
    install("b", needs("b", "ui.c/x", offers='"x"'))
    install("c", needs("c", "ui.a/x", key="optional", offers='"x"'))
    install("user", needs("user", "ui.a/x"))
    install("self", needs("self", "ui.self/x", offers='"x"'))
    plugins = discover()
    assert plugins["a"].reasons == ["plugins depend on each other in a loop: a → b → c → a"]
    assert plugins["b"].reasons == ["plugins depend on each other in a loop: b → c → a → b"]
    assert plugins["c"].status == "incompatible"
    assert plugins["self"].status == "incompatible"
    assert plugins["user"].reasons == ['needs ui.a/x, but the plugin "a" is incompatible']
