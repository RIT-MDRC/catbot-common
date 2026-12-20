"""Shared finite-numeric validators, standard library only.

One implementation for every consumer (profile loading, policy
protocol, supervisor configuration) so the copies cannot drift.
"""

import math
from collections.abc import Mapping
from typing import cast

JsonObject = dict[str, object]


def finite_number(value: object, name: str, *, positive: bool = False) -> float:
    if type(value) not in (int, float):
        raise ValueError(f"{name} must be finite numeric data")
    number = cast("float", value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite numeric data")
    if positive and number <= 0:
        raise ValueError(f"{name} must be positive")
    return number


def finite_values(
    values: object, size: int, name: str, *, allow_bool: bool = False
) -> list[float]:
    if not isinstance(values, (list, tuple)) or len(values) != size:
        raise ValueError(f"{name} must contain {size} values")
    if any(
        (isinstance(v, bool) and not allow_bool)
        or not isinstance(v, (int, float))
        or not math.isfinite(v)
        for v in values
    ):
        raise ValueError(f"{name} must contain finite numeric values")
    return list(values)


def validate_positive(values: Mapping[str, object]) -> None:
    for name, value in values.items():
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value <= 0
        ):
            raise ValueError(f"{name} must be positive and finite")
