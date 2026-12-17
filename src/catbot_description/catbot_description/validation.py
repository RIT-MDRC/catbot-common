"""Shared finite-numeric validators, standard library only.

One implementation for every consumer (profile loading, policy
protocol, supervisor configuration) so the copies cannot drift.
"""

import math
from collections.abc import Mapping

# Unvalidated JSON-shaped data: profile/protocol documents before the
# validators in this package have checked them. Never bare Any.
JsonValue = None | bool | int | float | str | list["JsonValue"] | dict[str, "JsonValue"]
JsonObject = dict[str, JsonValue]


def finite_number(value: object, name: str, *, positive: bool = False) -> float:
    if type(value) not in (int, float) or not math.isfinite(value):
        msg = f"{name} must be finite numeric data"
        raise ValueError(msg)
    if positive and value <= 0:
        msg = f"{name} must be positive"
        raise ValueError(msg)
    return value


def finite_values(
    values: object, size: int, name: str, *, allow_bool: bool = False
) -> list[float]:
    if not isinstance(values, (list, tuple)) or len(values) != size:
        msg = f"{name} must contain {size} values"
        raise ValueError(msg)
    if any(
        (isinstance(v, bool) and not allow_bool)
        or not isinstance(v, (int, float))
        or not math.isfinite(v)
        for v in values
    ):
        msg = f"{name} must contain finite numeric values"
        raise ValueError(msg)
    return list(values)


def validate_positive(values: Mapping[str, object]) -> None:
    for name, value in values.items():
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value <= 0
        ):
            msg = f"{name} must be positive and finite"
            raise ValueError(msg)
