import re
from pathlib import Path

import pytest
from rlgym_lab.core.capabilities import Capability
from rlgym_lab.core.manifest import Manifest, ManifestError, parse_manifest

SPEC = Path(__file__).parents[3] / "docs" / "specs" / "plugin-manifest.md"
MODULE = '[plugin]\nid = "a"\nkind = "module"\n[compat]\ncore = ">=0.1,<0.2"\n'
ADAPTER = MODULE.replace("module", "adapter")


def parse(text: str) -> Manifest:
    return parse_manifest(text, "0.1.0")


def reasons(text: str, core_version: str = "0.1.0") -> str:
    with pytest.raises(ManifestError) as error:
        parse_manifest(text, core_version)
    return "\n".join(error.value.reasons)


def test_examples_of_the_spec_are_valid() -> None:
    blocks = re.findall(r"```toml\n(.*?)```", SPEC.read_text("utf-8"), re.DOTALL)
    examples = {manifest.plugin.id: manifest for manifest in map(parse, blocks[1:])}  # the first is a pyproject.toml
    assert set(examples) == {"state-setter", "cartpole", "my-env", "human-player"}
    assert examples["state-setter"].offers == [Capability("ui", "state-setter/editor", 1)]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("[plugin", "not valid TOML"),
        ("", "plugin: is missing"),
        (MODULE + 'cor = "1"', "compat.cor: is not a known name"),
        (MODULE.replace(">=0.1,<0.2", "^0.1"), "is not a version range"),
        (MODULE.replace('"a"', '"core.a"'), "reserved for the built-in"),
        (MODULE.replace('"a"', '"a/b"'), "lowercase letters"),
        (MODULE + '[capabilities]\nrequires = ["mode.sandbox", "envs.renderer"]', "capabilities.requires[1]: "),
        (MODULE + '[capabilities]\nrequires = ["ui.editor"]', "must name the plugin"),
        (MODULE + '[capabilities]\nany_of = ["env.renderer"]', "capabilities.any_of[0]"),
        (MODULE + '[provides]\nui = ["editor@one"]', "not a valid name"),
        (MODULE + '[backend]\nentry = "a.backend"', "package.module:name"),
        (MODULE + '[ui]\nremote_entry = "ui/r.json"\nexposed = "./mount"\nplacement = "tab"', '"sdk" range'),
        (MODULE + '[ui]\nremote_entry = "../r.json"\nexposed = "./mount"\nplacement = "tab"', "inside the package"),
        (MODULE + '[ui]\nremote_entry = "C:/r.json"\nexposed = "./mount"\nplacement = "tab"', "inside the package"),
        (MODULE + '[[observers]]\nid = "x"\nentry = "a:X"\n' * 2, "[[observers]] have the same id"),
        (MODULE + "[settings]", "[settings] is reserved"),
        (MODULE + "[[converters]]\nid = 'x'\nversion = 1\ntype = 'a:T'\nentry = 'a:C'", 'for the kind "adapter"'),
        (ADAPTER + '[adapter]\nentry = "a:codec"', "adapter.state_type: is missing"),
        (ADAPTER + '[backend]\nentry = "a:create"', 'for the kind "module"'),
    ],
)
def test_mistakes_are_explained(text: str, expected: str) -> None:
    assert expected in reasons(text)


def test_core_range_is_reported_before_unknown_sections() -> None:
    assert reasons(MODULE + "[from_the_future]", "0.0.1") == "needs rlgym-lab <0.2,>=0.1, but 0.0.1 is installed"


def test_versions_only_matter_when_asked_for() -> None:
    offer = Capability.parse("ui.a/editor@2")
    assert Capability.parse("ui.a/editor").accepts(offer)
    assert Capability.parse("ui.a/editor@2").accepts(offer)
    assert not Capability.parse("ui.a/editor@1").accepts(offer)
    assert Capability.parse("policy.*").accepts(Capability.parse("policy.ppo"))
