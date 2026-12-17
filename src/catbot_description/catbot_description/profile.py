"""One hardware definition, projected into each consumer's existing interface."""

import copy
import hashlib
import json
import math
import os
from collections.abc import Collection
from pathlib import Path

from .validation import JsonObject
from .validation import finite_number as _number

SCHEMA_VERSION_GEOMETRY = 2
SCHEMA_VERSION_MODEL = 3
JOINT_LIMIT_COUNT = 2
QUATERNION_MIN_NORM = 1e-6
FULL_TURN_DEGREES = 360

ACTION_NAMES = tuple(
    f"{leg}_{joint}"
    for leg in ("fl", "fr", "rl", "rr")
    for joint in ("hip_abduction", "hip_flexion", "knee")
)


def default_mapping_path() -> Path:
    """The bundled legacy actuator mapping shared by policy and Pi gate.

    Owned here (not by catbot_policy, which lives in catbot-orin) so the
    Pi workspace, which has no policy package, can still resolve it.
    """
    return Path(__file__).with_name("default_mapping.json")


def default_profile_path() -> Path:
    """A deployed Orin-owned profile; Catbot has no hardware defaults."""
    return Path(
        os.environ.get("CATBOT_ROBOT_PROFILE", "~/.config/catbot/robot.json")
    ).expanduser()


def validate_actuator_names(names: object) -> None:
    """Validate the ordered logical actuator roster shared by mapping consumers."""
    if (
        not isinstance(names, list)
        or len(names) != len(ACTION_NAMES)
        or any(not isinstance(name, str) or not name.strip() for name in names)
        or len(set(names)) != len(ACTION_NAMES)
    ):
        msg = "Mapping must contain 12 unique actuator names"
        raise ValueError(msg)


def validate_joint_mapping(sign: float, offset: float, low: float, high: float) -> None:
    """Validate one logical-degree mapping, independent of its file format."""
    for value in (sign, offset, low, high):
        _number(value, "Joint mapping")
    if sign not in (-1, 1):
        msg = "Mapping signs must be +1 or -1"
        raise ValueError(msg)
    if low >= high:
        msg = "Mapping minimum must be below maximum"
        raise ValueError(msg)


def validate_mapping(data: JsonObject) -> None:
    """Validate legacy and projected mappings using the profile's invariants."""
    validate_actuator_names(data["actuator_names"])
    columns = []
    for key in ("signs", "offsets_degrees", "minimum_degrees", "maximum_degrees"):
        values = data[key]
        if not isinstance(values, (list, tuple)) or len(values) != len(ACTION_NAMES):
            msg = f"{key} must contain 12 values"
            raise ValueError(msg)
        columns.append(values)
    for values in zip(*columns, strict=True):
        validate_joint_mapping(*values)


def _keys(value: object, expected: Collection[str], name: str) -> None:
    if not isinstance(value, dict) or value.keys() != set(expected):
        msg = f"Invalid {name} fields; expected {sorted(expected)}"
        raise ValueError(msg)


def _vector(value: object, size: int, name: str) -> list[float]:
    if not isinstance(value, list) or len(value) != size:
        msg = f"{name} must contain {size} numbers"
        raise ValueError(msg)
    return [_number(v, name) for v in value]


def _merge(base: JsonObject, overlay: JsonObject) -> None:
    """Calibration may change known fields only; arrays replace atomically."""
    if not isinstance(overlay, dict):
        msg = "Calibration must be an object"
        raise TypeError(msg)
    for key, value in overlay.items():
        if key not in base:
            msg = f"Unknown calibration field: {key}"
            raise ValueError(msg)
        base_value = base[key]
        if isinstance(base_value, dict):
            if not isinstance(value, dict):
                msg = "Calibration must be an object"
                raise TypeError(msg)
            _merge(base_value, value)
        else:
            base[key] = copy.deepcopy(value)


def _read(source: str | Path | JsonObject) -> JsonObject:
    return (
        copy.deepcopy(source)
        if isinstance(source, dict)
        else json.loads(Path(source).expanduser().read_text())
    )


def load_profile(
    source: str | Path | JsonObject | None = None,
    calibration: str | Path | JsonObject | None = None,
) -> JsonObject:
    """Read a profile or resolved object, apply calibration, and validate it."""
    try:
        return _load_profile(source, calibration)
    except (KeyError, AttributeError, OverflowError) as error:
        msg = "Malformed hardware profile"
        raise ValueError(msg) from error


def _load_profile(
    source: str | Path | JsonObject | None = None,
    calibration: str | Path | JsonObject | None = None,
) -> JsonObject:
    data = _read(default_profile_path() if source in (None, "", "default") else source)
    for joint in data.get("joints", {}).values():
        joint.setdefault("screw_zero_offset_cm", None)
    _apply_calibration(data, calibration)
    _validate_profile_header(data)
    _keys(data["joints"], ACTION_NAMES, "joints")
    _validate_transmissions(data)
    _validate_joints(data)
    _validate_sensors(data)
    return data


def _apply_calibration(
    data: JsonObject, calibration: str | Path | JsonObject | None
) -> None:
    if not calibration:
        return
    overlay = _read(calibration)
    if not isinstance(overlay, dict) or not overlay.keys() <= {"joints", "sensors"}:
        msg = "Calibration may contain only joints and sensors"
        raise ValueError(msg)
    # Keep wiring, transmissions and physical limits in the robot design.
    for joint, values in overlay.get("joints", {}).items():
        if not isinstance(values, dict) or not values.keys() <= {
            "model_offset_deg",
            "screw_zero_offset_cm",
        }:
            msg = f"Invalid joint calibration: {joint}"
            raise ValueError(msg)
    _merge(data, overlay)


def _validate_profile_header(data: JsonObject) -> None:
    _keys(
        data,
        {"schema_version", "name", "joints", "transmissions", "sensors"}
        | (
            {"model"}
            if data.get("schema_version") == SCHEMA_VERSION_MODEL
            else {"geometry"}
            if data.get("schema_version") == SCHEMA_VERSION_GEOMETRY
            else set()
        )
        | (data.keys() & {"foundation", "world"}),
        "profile",
    )
    if type(data["schema_version"]) is not int or data["schema_version"] not in (
        1,
        2,
        3,
    ):
        msg = "Unsupported hardware profile schema_version"
        raise ValueError(msg)
    if data["schema_version"] == SCHEMA_VERSION_MODEL:
        _finite_model_data(data["model"])
    elif data["schema_version"] == SCHEMA_VERSION_GEOMETRY:
        _validate_geometry(data["geometry"])
    if "world" in data:
        if "model" not in data:
            msg = "World settings require a full model profile"
            raise ValueError(msg)
        _validate_world(data["world"])
    if "foundation" in data and (
        not isinstance(data["foundation"], dict)
        or not data["foundation"].keys() <= {"can_bus", "smbus2"}
    ):
        msg = "Invalid Foundation I/O settings"
        raise ValueError(msg)
    if not isinstance(data["name"], str) or not data["name"].strip():
        msg = "Profile name is required"
        raise ValueError(msg)


def _validate_transmissions(data: JsonObject) -> None:
    if not isinstance(data["transmissions"], dict) or not data["transmissions"]:
        msg = "Transmissions are required"
        raise ValueError(msg)
    for name, transmission in data["transmissions"].items():
        common = {"inverted", "trajectory_velocity", "trajectory_acceleration"}
        linkage = "ballscrew_linkage" in transmission
        _keys(
            transmission,
            common
            | ({"ballscrew_linkage"} if linkage else {"motor_turns_per_actuator_turn"})
            | ({"model"} if "model" in transmission else set()),
            name,
        )
        if type(transmission["inverted"]) is not bool:
            msg = "Transmission inverted must be boolean"
            raise ValueError(msg)
        if "model" in transmission:
            if data["schema_version"] != SCHEMA_VERSION_GEOMETRY:
                msg = "Transmission model settings require a version 2 profile"
                raise ValueError(msg)
            settings = transmission["model"]
            if not isinstance(settings, dict) or not settings.keys() <= {
                "joint_stiffness_nm_per_rad",
                "joint_damping_nms_per_rad",
                "backlash_deg",
            }:
                msg = "Invalid transmission model settings"
                raise ValueError(msg)
            for key, value in settings.items():
                _number(value, key, positive=key == "joint_stiffness_nm_per_rad")
                if value < 0:
                    msg = f"{key} must be nonnegative"
                    raise ValueError(msg)
        for key, unit in (
            ("trajectory_velocity", "motor_turns_per_second"),
            ("trajectory_acceleration", "motor_turns_per_second_squared"),
        ):
            _quantity(transmission[key], unit, key)
        if linkage:
            _validate_linkage(transmission["ballscrew_linkage"])
        else:
            _number(transmission["motor_turns_per_actuator_turn"], name, positive=True)


def _validate_joints(data: JsonObject) -> None:
    validate_actuator_names(
        [joint["actuator_name"] for joint in data["joints"].values()]
    )
    axes = set()
    for action, joint in data["joints"].items():
        _keys(
            joint,
            {
                "actuator_name",
                "model_sign",
                "model_offset_deg",
                "screw_zero_offset_cm",
                "limits_deg",
                "transmission",
                "mc",
            },
            action,
        )
        limits = joint["limits_deg"]
        if not isinstance(limits, list) or len(limits) != JOINT_LIMIT_COUNT:
            msg = "limits_deg must contain 2 numbers"
            raise ValueError(msg)
        low, high = limits
        validate_joint_mapping(
            joint["model_sign"], joint["model_offset_deg"], low, high
        )
        if joint["transmission"] not in data["transmissions"]:
            msg = "Unknown transmission"
            raise ValueError(msg)
        transmission = data["transmissions"][joint["transmission"]]
        if joint["screw_zero_offset_cm"] is not None:
            _number(joint["screw_zero_offset_cm"], "screw_zero_offset_cm")
            if "ballscrew_linkage" not in transmission:
                msg = "Screw zero offset requires a ballscrew transmission"
                raise ValueError(msg)
        if "ballscrew_linkage" in transmission:
            _reachable(transmission["ballscrew_linkage"], low, high)
        mc = joint["mc"]
        _keys(
            mc,
            {"bus", "axisID", "controller_reboot_axis", "control_mode", "input_mode"},
            "mc",
        )
        if not isinstance(mc["bus"], str) or not mc["bus"]:
            msg = "MC bus is required"
            raise ValueError(msg)
        for key in ("axisID", "controller_reboot_axis", "control_mode", "input_mode"):
            if type(mc[key]) is not int or mc[key] < 0:
                msg = f"Invalid MC {key}"
                raise ValueError(msg)
        axis = (mc["bus"], mc["axisID"])
        if axis in axes:
            msg = "Duplicate MC axis on bus"
            raise ValueError(msg)
        axes.add(axis)


def _validate_sensors(data: JsonObject) -> None:
    _keys(
        data["sensors"],
        {
            "body_to_camera_xyz",
            "body_from_camera_wxyz",
            "body_from_imu_wxyz",
            "imu_includes_gravity",
        },
        "sensors",
    )
    _vector(data["sensors"]["body_to_camera_xyz"], 3, "body_to_camera_xyz")
    for name in ("body_from_camera_wxyz", "body_from_imu_wxyz"):
        q = _vector(data["sensors"][name], 4, name)
        norm = math.hypot(*q)
        if not math.isfinite(norm) or norm < QUATERNION_MIN_NORM:
            msg = "Sensor quaternion must have a finite nonzero norm"
            raise ValueError(msg)
        if not math.isclose(norm, 1.0, rel_tol=0, abs_tol=1e-12):
            data["sensors"][name] = [v / norm for v in q]
    if type(data["sensors"]["imu_includes_gravity"]) is not bool:
        msg = "imu_includes_gravity must be boolean"
        raise ValueError(msg)


def _finite_model_data(value: object) -> None:
    """The pinned renderer owns the complete model schema; never fill defaults."""
    if not isinstance(value, dict) or not value:
        msg = "A complete model configuration is required"
        raise ValueError(msg)
    active = set()

    def resolve(key: str) -> object:
        item = value[key]
        if isinstance(item, dict):
            if (
                item.keys() != {"ref"}
                or not isinstance(item["ref"], str)
                or item["ref"] not in value
                or key in active
            ):
                msg = "Invalid or cyclic model setting reference"
                raise ValueError(msg)
            active.add(key)
            value[key] = copy.deepcopy(resolve(item["ref"]))
            active.remove(key)
        return value[key]

    for key in value:
        resolve(key)
    for key, item in value.items():
        if not isinstance(key, str):
            msg = "Model setting names must be strings"
            raise TypeError(msg)
        if type(item) is bool:
            continue
        if isinstance(item, list):
            for number in item:
                _number(number, key)
        else:
            _number(item, key)


def _validate_world(world: object) -> None:
    allowed = {
        "timestep_seconds",
        "gravity_mps2",
        "ground_friction",
        "ground_half_size_m",
        "initial_body_position_m",
    }
    if not isinstance(world, dict) or not world.keys() <= allowed:
        msg = "Invalid world settings"
        raise ValueError(msg)
    if "timestep_seconds" in world:
        _number(world["timestep_seconds"], "timestep_seconds", positive=True)
    for key in world.keys() - {"timestep_seconds"}:
        values = _vector(world[key], 3, key)
        if key == "ground_friction" and any(v < 0 for v in values):
            msg = "Ground friction must be nonnegative"
            raise ValueError(msg)
        if key == "ground_half_size_m" and any(v <= 0 for v in values):
            msg = "Ground dimensions must be positive"
            raise ValueError(msg)


def _validate_geometry(geometry: object) -> None:
    required = {"upper_length_m", "lower_length_m"}
    positive = required | {
        "torso_mass_kg",
        "hip_y_m",
        "upper_radius_m",
        "lower_radius_m",
        "foot_radius_m",
    }
    signed = {"front_hip_x_m", "rear_hip_x_m", "hip_z_m"}
    if (
        not isinstance(geometry, dict)
        or not required <= geometry.keys()
        or not geometry.keys() <= positive | signed | {"torso_size_m"}
    ):
        msg = "Invalid geometry fields"
        raise ValueError(msg)
    for key in geometry.keys() & (positive | signed):
        geometry[key] = float(_number(geometry[key], key, positive=key in positive))
    if "torso_size_m" in geometry:
        size = _vector(geometry["torso_size_m"], 3, "torso_size_m")
        if any(v <= 0 for v in size):
            msg = "Torso dimensions must be positive"
            raise ValueError(msg)
        geometry["torso_size_m"] = size
    if {"front_hip_x_m", "rear_hip_x_m"} <= geometry.keys() and geometry[
        "front_hip_x_m"
    ] <= geometry["rear_hip_x_m"]:
        msg = "Front hips must be ahead of rear hips"
        raise ValueError(msg)


def _quantity(value: object, unit: str, name: str) -> None:
    _keys(value, {"value", "unit"}, name)
    if value["unit"] != unit:
        msg = f"{name} requires {unit}"
        raise ValueError(msg)
    _number(value["value"], name, positive=True)


def _validate_linkage(link: JsonObject) -> None:
    _keys(
        link,
        {"L1", "L2", "A", "B", "ballscrew_travel_per_motor_turn", "x_offset"},
        "linkage",
    )
    for name in ("L1", "L2", "A", "B"):
        _number(link[name], name, positive=name in ("L1", "L2"))
    if _number(link["B"], "B") < 0:
        msg = "Linkage B must be nonnegative"
        raise ValueError(msg)
    pitch = link["ballscrew_travel_per_motor_turn"]
    _quantity(pitch, "millimeters", "ballscrew_travel_per_motor_turn")
    offset = link["x_offset"]
    _keys(offset, {"value", "unit"}, "x_offset")
    if not isinstance(offset, dict) or offset["unit"] != "centimeters":
        msg = "x_offset requires centimeters"
        raise ValueError(msg)
    _number(offset["value"], "x_offset")


def _reachable(link: JsonObject, low: float, high: float) -> None:
    # _validate_linkage has already checked these are finite numbers;
    # re-reading through _number narrows them for the arithmetic below.
    l1 = _number(link["L1"], "L1", positive=True)
    l2 = _number(link["L2"], "L2", positive=True)
    b = _number(link["B"], "B")
    # Check extrema across the whole interval, including interior multiples of pi.
    angles = [math.radians(low), math.radians(high)]
    if high - low >= FULL_TURN_DEGREES:
        angles += [0, math.pi]
    else:
        angles += [
            k * math.pi
            for k in range(
                math.ceil(angles[0] / math.pi), math.floor(angles[1] / math.pi) + 1
            )
        ]
    if any(abs(b - l1 * math.cos(a)) >= l2 for a in angles):
        msg = "Unreachable or singular linkage within joint limits"
        raise ValueError(msg)
    # The inverse used for measured feedback selects one assembly branch.
    for degrees in (low, high):
        angle = math.radians(degrees)
        vertical = b - l1 * math.cos(angle)
        root = math.sqrt(l2**2 - vertical**2)
        slope = -l1 * math.cos(angle) - vertical * l1 * math.sin(angle) / root
        if abs(slope) < 1e-9 * max(1, l1):
            msg = "Singular knee linkage at joint limit"
            raise ValueError(msg)
        horizontal = -l1 * math.sin(angle) + root
        distance = math.hypot(horizontal, b)
        if not distance or not math.isfinite(distance):
            msg = "Invalid knee linkage assembly"
            raise ValueError(msg)
        cosine = (l1**2 + distance**2 - l2**2) / (2 * l1 * distance)
        if not math.isfinite(cosine) or abs(cosine) > 1 + 1e-10:
            msg = "Unreachable knee linkage assembly"
            raise ValueError(msg)
        recovered = (
            math.degrees(
                math.atan2(b, horizontal) + math.acos(max(-1.0, min(1.0, cosine)))
            )
            - 90
        )
        if not math.isclose(recovered, degrees, rel_tol=0, abs_tol=1e-6):
            msg = "Joint limits exceed the invertible knee linkage range"
            raise ValueError(msg)


def profile_hash(profile: JsonObject) -> str:
    return hashlib.sha256(
        json.dumps(
            profile, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def to_mapping(profile: JsonObject) -> JsonObject:
    joints = [profile["joints"][name] for name in ACTION_NAMES]
    return {
        "actuator_names": [j["actuator_name"] for j in joints],
        "signs": [j["model_sign"] for j in joints],
        "offsets_degrees": [j["model_offset_deg"] for j in joints],
        "minimum_degrees": [j["limits_deg"][0] for j in joints],
        "maximum_degrees": [j["limits_deg"][1] for j in joints],
    }


def resolve_profile(
    profile: str = "", calibration: str = "", resolved: str = ""
) -> JsonObject:
    if resolved:
        if profile or calibration:
            msg = "Use resolved robot_description or profile/calibration, not both"
            raise ValueError(msg)
        return load_profile(json.loads(resolved))
    return load_profile(profile, calibration)


def resolve_mapping(
    mapping_file: str = "",
    profile: str = "",
    calibration: str = "",
    resolved: str = "",
) -> tuple[JsonObject, JsonObject | None]:
    if mapping_file:
        if profile or calibration or resolved:
            msg = "Legacy mapping_file cannot override a robot profile"
            raise ValueError(msg)
        return _read(mapping_file), None
    description = resolve_profile(profile, calibration, resolved)
    return to_mapping(description), description


def foundation_config(config: JsonObject, profile: JsonObject) -> JsonObject:
    """Project profile data into registered Foundation parsers, preserving order."""
    result = copy.deepcopy(profile.get("foundation", {}))
    if (config.keys() - {"robot_profile"}) & result.keys():
        msg = "Foundation I/O must be defined once in the selected profile"
        raise ValueError(msg)
    result.update(copy.deepcopy(config))
    result.pop("robot_profile", None)
    for key in ("actuator_motion_profile", "odrive_motor", "actuator"):
        if key in result:
            msg = f"Hardware {key} must be defined in the robot profile only"
            raise ValueError(msg)
    profiles, motors, actuators = {}, {}, {}
    for joint in profile["joints"].values():
        name = joint["actuator_name"]
        if joint["mc"]["bus"] not in result.get("can_bus", {}):
            msg = f"Unknown CAN bus for {name}"
            raise ValueError(msg)
        motion = copy.deepcopy(profile["transmissions"][joint["transmission"]])
        motion.pop("model", None)
        if joint["screw_zero_offset_cm"] is not None:
            motion["ballscrew_linkage"]["x_offset"] = {
                "value": joint["screw_zero_offset_cm"],
                "unit": "centimeters",
            }
        motion["position_min"] = {"value": joint["limits_deg"][0], "unit": "degrees"}
        motion["position_max"] = {"value": joint["limits_deg"][1], "unit": "degrees"}
        profiles[name] = motion
        motors[name] = copy.deepcopy(joint["mc"])
        actuators[name] = {"motor": name, "profile": name}
    result.update(
        actuator_motion_profile=profiles, odrive_motor=motors, actuator=actuators
    )
    return result
