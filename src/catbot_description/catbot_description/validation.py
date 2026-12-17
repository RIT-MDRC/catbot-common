"""Shared finite-numeric validators, standard library only.

One implementation for every consumer (profile loading, policy
protocol, supervisor configuration) so the copies cannot drift.
"""

import math
from collections.abc import Mapping
from typing import cast

# Unvalidated JSON-shaped data: profile/protocol documents before the
# validators in this package have checked them. Values stay object
# until a validator narrows them. Never bare Any. (A recursive
# JsonValue union was tried in the ANN family; it multiplied every
# nested access into five ty diagnostics, 577 baseline entries
# against 78 for this alias, for no extra safety pre-validation.)
JsonObject = dict[str, object]


def finite_number(value: object, name: str, *, positive: bool = False) -> float:
    if type(value) not in (int, float):
        msg = f"{name} must be finite numeric data"
        raise ValueError(msg)
    number = cast("float", value)
    if not math.isfinite(number):
        msg = f"{name} must be finite numeric data"
        raise ValueError(msg)
    if positive and number <= 0:
        msg = f"{name} must be positive"
        raise ValueError(msg)
    return number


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
