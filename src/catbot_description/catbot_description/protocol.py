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
COMMAND_BITS = PROTOCOL["can_command_bits"]
COMMAND_MASK = (1 << COMMAND_BITS) - 1
HEARTBEAT_COMMAND = PROTOCOL["heartbeat_command"]
DBC_FILE = PROTOCOL.get("dbc_file")


class MotorState(IntEnum):
    UNDEFINED = PROTOCOL["MotorState"]["UNDEFINED"]
    IDLE = PROTOCOL["MotorState"]["IDLE"]
    STARTUP_SEQUENCE = PROTOCOL["MotorState"]["STARTUP_SEQUENCE"]
    FULL_CALIBRATION_SEQUENCE = PROTOCOL["MotorState"]["FULL_CALIBRATION_SEQUENCE"]
    MOTOR_CALIBRATION = PROTOCOL["MotorState"]["MOTOR_CALIBRATION"]
    ENCODER_INDEX_SEARCH = PROTOCOL["MotorState"]["ENCODER_INDEX_SEARCH"]
    ENCODER_OFFSET_CALIBRATION = PROTOCOL["MotorState"]["ENCODER_OFFSET_CALIBRATION"]
    CLOSED_LOOP_CONTROL = PROTOCOL["MotorState"]["CLOSED_LOOP_CONTROL"]
    LOCKIN_SPIN = PROTOCOL["MotorState"]["LOCKIN_SPIN"]
    ENCODER_DIR_FIND = PROTOCOL["MotorState"]["ENCODER_DIR_FIND"]
    HOMING = PROTOCOL["MotorState"]["HOMING"]
    ENCODER_HALL_POLARITY_CALIBRATION = PROTOCOL["MotorState"][
        "ENCODER_HALL_POLARITY_CALIBRATION"
    ]
    ENCODER_HALL_PHASE_CALIBRATION = PROTOCOL["MotorState"][
        "ENCODER_HALL_PHASE_CALIBRATION"
    ]


class InputMode(IntEnum):
    INACTIVE = PROTOCOL["InputMode"]["INACTIVE"]
    PASSTHROUGH = PROTOCOL["InputMode"]["PASSTHROUGH"]
    VEL_RAMP = PROTOCOL["InputMode"]["VEL_RAMP"]
    POS_FILTER = PROTOCOL["InputMode"]["POS_FILTER"]
    MIX_CHANNELS = PROTOCOL["InputMode"]["MIX_CHANNELS"]
    TRAP_TRAJ = PROTOCOL["InputMode"]["TRAP_TRAJ"]
    TORQUE_RAMP = PROTOCOL["InputMode"]["TORQUE_RAMP"]
    MIRROR = PROTOCOL["InputMode"]["MIRROR"]
    TUNING = PROTOCOL["InputMode"]["TUNING"]


class ControlMode(IntEnum):
    VOLTAGE_CONTROL = PROTOCOL["ControlMode"]["VOLTAGE_CONTROL"]
    TORQUE_CONTROL = PROTOCOL["ControlMode"]["TORQUE_CONTROL"]
    VELOCITY_CONTROL = PROTOCOL["ControlMode"]["VELOCITY_CONTROL"]
    POSITION_CONTROL = PROTOCOL["ControlMode"]["POSITION_CONTROL"]
