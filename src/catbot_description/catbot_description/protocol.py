"""Shared firmware protocol data, without GPIO/CAN initialization.

Moved from foundation (Phase 2 of the catbot-common plan): the
MotorState/ControlMode/InputMode values and CAN command layout are
cross-machine agreement data. The bundled hardware_protocol.json
carries no dbc_file; Foundation, which owns the CAN database,
points CATBOT_PROTOCOL_CONFIG at its own copy with dbc_file set,
and load_protocol still rejects a configured DBC that is missing.
"""

import json
import os
from enum import IntEnum
from pathlib import Path

from .validation import JsonObject

PROTOCOL_VALUE_MAX = 255
CAN_COMMAND_BITS_MAX = 10


def load_protocol(path: str | Path) -> JsonObject:
    data = json.loads(Path(path).read_text())
    for group in ("MotorState", "ControlMode", "InputMode"):
        values = list(data[group].values())
        if (
            not values
            or any(
                type(value) is not int or not 0 <= value <= PROTOCOL_VALUE_MAX
                for value in values
            )
            or len(values) != len(set(values))
        ):
            msg = f"Invalid or duplicate protocol values in {group}"
            raise ValueError(msg)
    bits = data["can_command_bits"]
    heartbeat = data["heartbeat_command"]
    if (
        type(bits) is not int
        or not 1 <= bits <= CAN_COMMAND_BITS_MAX
        or type(heartbeat) is not int
        or not 0 <= heartbeat < 1 << bits
    ):
        msg = "Invalid CAN command layout"
        raise ValueError(msg)
    if "dbc_file" in data:
        dbc = Path(data["dbc_file"]).expanduser()
        data["dbc_file"] = str(
            dbc if dbc.is_absolute() else Path(path).resolve().parent / dbc
        )
        if not Path(data["dbc_file"]).is_file():
            msg = "Configured CAN DBC does not exist"
            raise ValueError(msg)
    return data


PROTOCOL_FILE = Path(
    os.environ.get("CATBOT_PROTOCOL_CONFIG")
    or Path(__file__).with_name("hardware_protocol.json")
).expanduser()
PROTOCOL = load_protocol(PROTOCOL_FILE)


def _protocol_int(group: str, name: str) -> int:
    """One validated protocol value; load_protocol already checked it."""
    values = PROTOCOL[group]
    if isinstance(values, dict):
        value = values.get(name)
        if type(value) is int:
            return value
    msg = f"Invalid or duplicate protocol values in {group}"
    raise ValueError(msg)


def _protocol_setting(name: str) -> int:
    value = PROTOCOL[name]
    if type(value) is int:
        return value
    msg = "Invalid CAN command layout"
    raise ValueError(msg)


COMMAND_BITS = _protocol_setting("can_command_bits")
COMMAND_MASK = (1 << COMMAND_BITS) - 1
HEARTBEAT_COMMAND = _protocol_setting("heartbeat_command")
_dbc_file = PROTOCOL.get("dbc_file")
DBC_FILE = _dbc_file if isinstance(_dbc_file, str) else None


class MotorState(IntEnum):
    UNDEFINED = _protocol_int("MotorState", "UNDEFINED")
    IDLE = _protocol_int("MotorState", "IDLE")
    STARTUP_SEQUENCE = _protocol_int("MotorState", "STARTUP_SEQUENCE")
    FULL_CALIBRATION_SEQUENCE = _protocol_int("MotorState", "FULL_CALIBRATION_SEQUENCE")
    MOTOR_CALIBRATION = _protocol_int("MotorState", "MOTOR_CALIBRATION")
    ENCODER_INDEX_SEARCH = _protocol_int("MotorState", "ENCODER_INDEX_SEARCH")
    ENCODER_OFFSET_CALIBRATION = _protocol_int(
        "MotorState", "ENCODER_OFFSET_CALIBRATION"
    )
    CLOSED_LOOP_CONTROL = _protocol_int("MotorState", "CLOSED_LOOP_CONTROL")
    LOCKIN_SPIN = _protocol_int("MotorState", "LOCKIN_SPIN")
    ENCODER_DIR_FIND = _protocol_int("MotorState", "ENCODER_DIR_FIND")
    HOMING = _protocol_int("MotorState", "HOMING")
    ENCODER_HALL_POLARITY_CALIBRATION = _protocol_int(
        "MotorState", "ENCODER_HALL_POLARITY_CALIBRATION"
    )
    ENCODER_HALL_PHASE_CALIBRATION = _protocol_int(
        "MotorState", "ENCODER_HALL_PHASE_CALIBRATION"
    )


class InputMode(IntEnum):
    INACTIVE = _protocol_int("InputMode", "INACTIVE")
    PASSTHROUGH = _protocol_int("InputMode", "PASSTHROUGH")
    VEL_RAMP = _protocol_int("InputMode", "VEL_RAMP")
    POS_FILTER = _protocol_int("InputMode", "POS_FILTER")
    MIX_CHANNELS = _protocol_int("InputMode", "MIX_CHANNELS")
    TRAP_TRAJ = _protocol_int("InputMode", "TRAP_TRAJ")
    TORQUE_RAMP = _protocol_int("InputMode", "TORQUE_RAMP")
    MIRROR = _protocol_int("InputMode", "MIRROR")
    TUNING = _protocol_int("InputMode", "TUNING")


class ControlMode(IntEnum):
    VOLTAGE_CONTROL = _protocol_int("ControlMode", "VOLTAGE_CONTROL")
    TORQUE_CONTROL = _protocol_int("ControlMode", "TORQUE_CONTROL")
    VELOCITY_CONTROL = _protocol_int("ControlMode", "VELOCITY_CONTROL")
    POSITION_CONTROL = _protocol_int("ControlMode", "POSITION_CONTROL")
