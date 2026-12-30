import enum
from typing import Any, cast

import numpy as np
import pytest
from rlgym_lab.core.formats import common_format, format_of, merge_formats
from rlgym_lab.core.plain import NotPlainError, to_plain


class Color(enum.IntEnum):
    BLUE = 1


class Name(str, enum.Enum):
    BLUE = "blue"


class Custom:
    pass


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        (True, True),
        (2**64 - 1, 2**64 - 1),
        ((1, (2.0, "x")), [1, [2.0, "x"]]),
        ({"a": (1,)}, {"a": [1]}),
        ([1.0, 2.0], [1.0, 2.0]),
        ([True, 1, 1.0], [True, 1, 1.0]),
        ([], []),
        (Color.BLUE, 1),
        (Name.BLUE, "blue"),
        (np.float64(0.5), 0.5),
        (np.float32(0.5), 0.5),
        (np.int64(3), 3),
        (np.bool_(True), True),
        ([np.float32(0.5)], [0.5]),
    ],
)
def test_plain_values(value: Any, expected: Any) -> None:
    plain = to_plain(value)
    assert plain == expected
    assert type(plain) is type(expected)
    if isinstance(expected, list):
        assert list(map(type, plain)) == list(map(type, cast(list[Any], expected)))


def test_arrays_are_kept() -> None:
    array = np.zeros((2, 3), np.float32)
    assert to_plain({"x": [array]})["x"][0] is array


def test_lists_are_copied() -> None:
    value = {"x": [1.0, 2.0]}
    plain = to_plain(value)
    value["x"][0] = 5.0
    assert plain == {"x": [1.0, 2.0]}


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        (Custom(), f"{__name__}.Custom is"),
        ({1, 2}, "set is"),
        (b"x", "bytes is"),
        (1j, "complex is"),
        ({1: 2}, "a dict with keys that aren't text is"),
        (2**64, "a number over 64 bits is"),
        (np.array([Custom()]), "an array of object is"),
        (np.array(["x"]), "an array of <U1 is"),
        (np.datetime64("2026-01-01"), "numpy.datetime64 is"),
    ],
)
def test_values_that_are_not_plain(value: Any, reason: str) -> None:
    with pytest.raises(NotPlainError) as error:
        to_plain({"deep": [value]})
    assert str(error.value) == f"{reason} not a plain value"
    assert to_plain({"deep": [value, 1]}, lambda _: "replaced") == {"deep": ["replaced", 1]}


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, "null"),
        (True, "bool"),
        (1, "int64"),
        (0.5, "float64"),
        ("x", "str"),
        (np.zeros(92, np.float32), "nd:float32[92]"),
        (np.zeros((3, 4), np.int64), "nd:int64[3,4]"),
        (np.zeros((), np.bool_), "nd:bool[]"),
        ([1.0, 2.0], "list<float64>"),
        ([1, 2.0, None], "list<float64>"),
        ([1, "x"], "list<any>"),
        ([], "list<null>"),
        ([[1], [2]], "list<list<int64>>"),
        ([{"x": 1}], "list<any>"),
        ({"x": 1, "y": {"z": None}}, {"x": "int64", "y": {"z": "null"}}),
    ],
)
def test_formats(value: Any, expected: Any) -> None:
    assert format_of(value) == expected


@pytest.mark.parametrize(
    ("known", "new", "expected"),
    [
        ("null", "bool", "bool"),
        ("bool", "null", "bool"),
        ("any", "bool", "any"),
        ("int64", "float64", "float64"),
        ("float64", "int64", "float64"),
        ("bool", "int64", None),
        ("nd:float32[92]", "nd:float32[98]", "nd:float32[92]"),
        ("nd:float32[92]", "nd:float32[9,2]", None),
        ("nd:float32[92]", "nd:float64[92]", None),
        ("nd:int8[4]", "nd:int64[4]", None),
        ("list<null>", "list<str>", "list<str>"),
        ("list<int64>", "list<str>", None),
        ("list<int64>", "int64", None),
        ({"x": "null"}, {"x": "bool", "y": "str"}, {"x": "bool", "y": "str"}),
        ({"x": "bool", "y": "str"}, {"x": "bool"}, {"x": "bool", "y": "str"}),
        ({"x": "bool"}, {"x": "str"}, None),
        ({"x": "bool"}, "str", None),
    ],
)
def test_merging_formats(known: Any, new: Any, expected: Any) -> None:
    assert merge_formats(known, new) == expected


def test_common_format_of_the_agents() -> None:
    assert common_format(["null", "bool", "bool"]) == "bool"
    assert common_format(["str", "bool", "str"]) == "any"
    assert common_format([]) == "null"
