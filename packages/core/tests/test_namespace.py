from importlib.util import find_spec

import rlgym_lab.core


def test_namespace_is_shared() -> None:
    # An __init__.py in rlgym_lab would hide the other distributions.
    spec = find_spec("rlgym_lab")
    assert spec is not None and spec.origin is None
    assert find_spec("rlgym_lab.channels") is not None
    assert rlgym_lab.core.__version__
