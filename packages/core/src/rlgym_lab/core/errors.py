"""Turns pydantic's errors into words the user can read."""

from pydantic import ValidationError

_MESSAGES = {
    "missing": "is missing",
    "extra_forbidden": "is not a known name",  # in a model
    "unexpected_keyword_argument": "is not a known name",  # in a dataclass
}


def describe_errors(error: ValidationError) -> list[str]:
    """List every problem, with the place of the value.

    :param error: what pydantic raised.
    :type error: ValidationError
    :return: one text per problem, such as ``cart.x: Input should be a valid number``.
    :rtype: list[str]
    """
    problems: list[str] = []
    for item in error.errors(include_url=False):
        where = "".join(f"[{part}]" if isinstance(part, int) else f".{part}" for part in item["loc"]).lstrip(".")
        message = _MESSAGES.get(item["type"], item["msg"].removeprefix("Value error, "))
        problems.append(f"{where}: {message}" if where else message)
    return problems
