"""Shared finite-numeric validators, standard library only.

One implementation for every consumer (profile loading, policy
protocol, supervisor configuration) so the copies cannot drift.
"""

import math


def finite_number(value, name, *, positive=False):
    if type(value) not in (int, float) or not math.isfinite(value):
        msg = f"{name} must be finite numeric data"
        raise ValueError(msg)
    if positive and value <= 0:
        msg = f"{name} must be positive"
        raise ValueError(msg)
    return value


def finite_values(values, size, name, *, allow_bool=False):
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


def validate_positive(values):
    for name, value in values.items():
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value <= 0
        ):
            msg = f"{name} must be positive and finite"
            raise ValueError(msg)
