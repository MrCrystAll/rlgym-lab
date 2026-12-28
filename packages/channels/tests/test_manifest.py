import sys
from importlib.metadata import entry_points
from importlib.resources import files

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib


def test_manifest_matches_the_entry_point() -> None:
    (entry_point,) = entry_points(group="rlgym_lab.plugins", name="channels")
    manifest = tomllib.loads((files(entry_point.value) / "rlgym_lab.toml").read_text("utf-8"))
    assert manifest["plugin"]["id"] == entry_point.name
