"""Explain the feedback condition that prevented a script from advancing."""

from collections.abc import Iterable, Mapping
from typing import Protocol


class MotorErrorState(Protocol):
    """Structural view of one actuator's BodyErrorState entry."""

    heartbeat_available: bool
    axis_error_flags: int


# Actuator error fields in BodyErrorState order. Defined here, in
# the shared core, so Pi homing/recovery and script reporting read
# one list; homing imports it from here after the Phase 3 switch.
ERROR_FIELDS = (
    "axis_error_flags",
    "motor_error_flags",
    "encoder_error_flags",
    "sensorless_error_flags",
    "controller_error_flags",
)


def clear_timeout_reason(
    body: Mapping[str, MotorErrorState],
    names: Iterable[str],
    timeout: float,
    fresh: bool,
) -> str:
    prefix = f"Script step timed out: wait_clear ({timeout:g} s). "
    if not fresh:
        return prefix + "No fresh /body/state/error feedback; check Foundation and CAN."
    blocked = []
    for name in names:
        state = body.get(name)
        if state is None:
            blocked.append(f"{name}: missing motor status")
        elif not state.heartbeat_available:
            blocked.append(f"{name}: no fresh CAN heartbeat")
        elif state.axis_error_flags:
            faults = []
            for field in ERROR_FIELDS:
                value = getattr(state, field)
                if value:
                    labels = getattr(state, field.replace("_flags", "_messages"), ())
                    joined = ", ".join(labels or ("UNDECODED",))
                    faults.append(
                        f"{field.removesuffix('_error_flags')}={value} [{joined}]"
                    )
            blocked.append(f"{name}: {', '.join(faults)}")
    if not blocked:
        return (
            prefix + "Clearance was not confirmed before the deadline; the latest "
            "report has no blocking axis faults."
        )
    return (
        prefix
        + "Motor errors did not clear: "
        + "; ".join(blocked)
        + ". Resolve these faults or missing heartbeats before retrying."
    )
