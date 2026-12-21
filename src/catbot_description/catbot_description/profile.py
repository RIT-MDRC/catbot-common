"""One hardware definition, projected into each consumer's existing interface."""

import copy
import hashlib
import json
import math
import os
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import TypedDict

from .validation import JsonObject, finite_values, json_list, json_object, json_string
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


class MappingData(TypedDict):
    """Actuator mapping lists produced by to_mapping and resolve_mapping."""

    actuator_names: list[str]
    signs: list[float]
    offsets_degrees: list[float]
    minimum_degrees: list[float]
    maximum_degrees: list[float]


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
        raise ValueError("Mapping must contain 12 unique actuator names")


def validate_joint_mapping(sign: float, offset: float, low: float, high: float) -> None:
    """Validate one logical-degree mapping, independent of its file format."""
    for value in (sign, offset, low, high):
        _number(value, "Joint mapping")
    if sign not in (-1, 1):
        raise ValueError("Mapping signs must be +1 or -1")
    if low >= high:
        raise ValueError("Mapping minimum must be below maximum")


def validate_mapping(data: Mapping[str, object]) -> None:
    """Validate legacy and projected mappings using the profile's invariants."""
    missing = [
        key
        for key in (
            "actuator_names",
            "signs",
            "offsets_degrees",
            "minimum_degrees",
            "maximum_degrees",
        )
        if key not in data
    ]
    if missing:
        raise ValueError(f"Mapping is missing fields: {', '.join(missing)}")
    validate_actuator_names(data["actuator_names"])
    columns = []
    for key in ("signs", "offsets_degrees", "minimum_degrees", "maximum_degrees"):
        values = data[key]
        if not isinstance(values, (list, tuple)) or len(values) != len(ACTION_NAMES):
            raise ValueError(f"{key} must contain 12 values")
        columns.append(values)
    for values in zip(*columns, strict=True):
        validate_joint_mapping(*values)


def _mapping_data(data: Mapping[str, object]) -> MappingData:
    validate_mapping(data)
    return {
        "actuator_names": [
            json_string(name, "actuator_names")
            for name in json_list(data["actuator_names"], "actuator_names")
        ],
        "signs": finite_values(data["signs"], len(ACTION_NAMES), "signs"),
        "offsets_degrees": finite_values(
            data["offsets_degrees"], len(ACTION_NAMES), "offsets_degrees"
        ),
        "minimum_degrees": finite_values(
            data["minimum_degrees"], len(ACTION_NAMES), "minimum_degrees"
        ),
        "maximum_degrees": finite_values(
            data["maximum_degrees"], len(ACTION_NAMES), "maximum_degrees"
        ),
    }


def _keys(value: object, expected: Collection[str], name: str) -> JsonObject:
    if not isinstance(value, dict) or value.keys() != set(expected):
        raise ValueError(f"Invalid {name} fields; expected {sorted(expected)}")
    return value


def _vector(value: object, size: int, name: str) -> list[float]:
    if not isinstance(value, list) or len(value) != size:
        raise ValueError(f"{name} must contain {size} numbers")
    return [_number(v, name) for v in value]


def _merge(base: JsonObject, overlay: JsonObject) -> None:
    """Calibration may change known fields only; arrays replace atomically."""
    if not isinstance(overlay, dict):
        raise TypeError("Calibration must be an object")
    for key, value in overlay.items():
        if key not in base:
            raise ValueError(f"Unknown calibration field: {key}")
        base_value = base[key]
        if isinstance(base_value, dict):
            if not isinstance(value, dict):
                raise TypeError("Calibration must be an object")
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
        raise ValueError("Malformed hardware profile") from error


def _load_profile(
    source: str | Path | JsonObject | None = None,
    calibration: str | Path | JsonObject | None = None,
) -> JsonObject:
    data = _read(default_profile_path() if source in (None, "", "default") else source)
    joints = data.get("joints", {})
    if isinstance(joints, dict):
        for joint in joints.values():
            if isinstance(joint, dict):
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
        raise ValueError("Calibration may contain only joints and sensors")
    # Keep wiring, transmissions and physical limits in the robot design.
    for joint, values in json_object(overlay.get("joints", {}), "joints").items():
        if not isinstance(values, dict) or not values.keys() <= {
            "model_offset_deg",
            "screw_zero_offset_cm",
        }:
            raise ValueError(f"Invalid joint calibration: {joint}")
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
        raise ValueError("Unsupported hardware profile schema_version")
    if data["schema_version"] == SCHEMA_VERSION_MODEL:
        _finite_model_data(data["model"])
    elif data["schema_version"] == SCHEMA_VERSION_GEOMETRY:
        _validate_geometry(data["geometry"])
    if "world" in data:
        if "model" not in data:
            raise ValueError("World settings require a full model profile")
        _validate_world(data["world"])
    if "foundation" in data and (
        not isinstance(data["foundation"], dict)
        or not data["foundation"].keys() <= {"can_bus", "smbus2"}
    ):
        raise ValueError("Invalid Foundation I/O settings")
    if not isinstance(data["name"], str) or not data["name"].strip():
        raise ValueError("Profile name is required")


def _validate_transmissions(data: JsonObject) -> None:
    transmissions = data["transmissions"]
    if not isinstance(transmissions, dict) or not transmissions:
        raise ValueError("Transmissions are required")
    for name, raw_transmission in transmissions.items():
        transmission = json_object(raw_transmission, name)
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
            raise ValueError("Transmission inverted must be boolean")
        if "model" in transmission:
            if data["schema_version"] != SCHEMA_VERSION_GEOMETRY:
                raise ValueError(
                    "Transmission model settings require a version 2 profile"
                )
            settings = transmission["model"]
            if not isinstance(settings, dict) or not settings.keys() <= {
                "joint_stiffness_nm_per_rad",
                "joint_damping_nms_per_rad",
                "backlash_deg",
            }:
                raise ValueError("Invalid transmission model settings")
            for key, value in settings.items():
                _number(value, key, positive=key == "joint_stiffness_nm_per_rad")
                if value < 0:
                    raise ValueError(f"{key} must be nonnegative")
        for key, unit in (
            ("trajectory_velocity", "motor_turns_per_second"),
            ("trajectory_acceleration", "motor_turns_per_second_squared"),
        ):
            _quantity(transmission[key], unit, key)
        if linkage:
            _validate_linkage(json_object(transmission["ballscrew_linkage"], "linkage"))
        else:
            _number(transmission["motor_turns_per_actuator_turn"], name, positive=True)


def _validate_joints(data: JsonObject) -> None:
    joints = _keys(data["joints"], ACTION_NAMES, "joints")
    validate_actuator_names(
        [json_object(joint, "joints")["actuator_name"] for joint in joints.values()]
    )
    axes = set()
    transmissions = json_object(data["transmissions"], "transmissions")
    for action, raw_joint in joints.items():
        joint = _keys(
            raw_joint,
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
            raise ValueError("limits_deg must contain 2 numbers")
        low = _number(limits[0], "Joint mapping")
        high = _number(limits[1], "Joint mapping")
        validate_joint_mapping(
            _number(joint["model_sign"], "Joint mapping"),
            _number(joint["model_offset_deg"], "Joint mapping"),
            low,
            high,
        )
        transmission_name = json_string(joint["transmission"], "transmission")
        if transmission_name not in transmissions:
            raise ValueError("Unknown transmission")
        transmission = json_object(transmissions[transmission_name], "transmission")
        if joint["screw_zero_offset_cm"] is not None:
            _number(joint["screw_zero_offset_cm"], "screw_zero_offset_cm")
            if "ballscrew_linkage" not in transmission:
                raise ValueError("Screw zero offset requires a ballscrew transmission")
        if "ballscrew_linkage" in transmission:
            _reachable(
                json_object(transmission["ballscrew_linkage"], "linkage"), low, high
            )
        mc = _keys(
            joint["mc"],
            {"bus", "axisID", "controller_reboot_axis", "control_mode", "input_mode"},
            "mc",
        )
        if not isinstance(mc["bus"], str) or not mc["bus"]:
            raise ValueError("MC bus is required")
        for key in ("axisID", "controller_reboot_axis", "control_mode", "input_mode"):
            value = mc[key]
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"Invalid MC {key}")
        axis = (mc["bus"], mc["axisID"])
        if axis in axes:
            raise ValueError("Duplicate MC axis on bus")
        axes.add(axis)


def _validate_sensors(data: JsonObject) -> None:
    sensors = _keys(
        data["sensors"],
        {
            "body_to_camera_xyz",
            "body_from_camera_wxyz",
            "body_from_imu_wxyz",
            "imu_includes_gravity",
        },
        "sensors",
    )
    _vector(sensors["body_to_camera_xyz"], 3, "body_to_camera_xyz")
    for name in ("body_from_camera_wxyz", "body_from_imu_wxyz"):
        q = _vector(sensors[name], 4, name)
        norm = math.hypot(*q)
        if not math.isfinite(norm) or norm < QUATERNION_MIN_NORM:
            raise ValueError("Sensor quaternion must have a finite nonzero norm")
        if not math.isclose(norm, 1.0, rel_tol=0, abs_tol=1e-12):
            sensors[name] = [v / norm for v in q]
    if type(sensors["imu_includes_gravity"]) is not bool:
        raise ValueError("imu_includes_gravity must be boolean")


def _finite_model_data(value: object) -> None:
    """The pinned renderer owns the complete model schema; never fill defaults."""
    if not isinstance(value, dict) or not value:
        raise ValueError("A complete model configuration is required")
    model: JsonObject = value
    active = set()

    def resolve(key: str) -> object:
        item = model[key]
        if isinstance(item, dict):
            if (
                item.keys() != {"ref"}
                or not isinstance(item["ref"], str)
                or item["ref"] not in model
                or key in active
            ):
                raise ValueError("Invalid or cyclic model setting reference")
            active.add(key)
            model[key] = copy.deepcopy(resolve(item["ref"]))
            active.remove(key)
        return model[key]

    for key in model:
        resolve(key)
    for key, item in model.items():
        if not isinstance(key, str):
            raise TypeError("Model setting names must be strings")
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
        raise ValueError("Invalid world settings")
    if "timestep_seconds" in world:
        _number(world["timestep_seconds"], "timestep_seconds", positive=True)
    for key in world.keys() - {"timestep_seconds"}:
        values = _vector(world[key], 3, key)
        if key == "ground_friction" and any(v < 0 for v in values):
            raise ValueError("Ground friction must be nonnegative")
        if key == "ground_half_size_m" and any(v <= 0 for v in values):
            raise ValueError("Ground dimensions must be positive")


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
        raise ValueError("Invalid geometry fields")
    fields: JsonObject = geometry
    numbers = {
        key: float(_number(fields[key], key, positive=key in positive))
        for key in fields.keys() & (positive | signed)
    }
    fields.update(numbers)
    if "torso_size_m" in fields:
        size = _vector(fields["torso_size_m"], 3, "torso_size_m")
        if any(v <= 0 for v in size):
            raise ValueError("Torso dimensions must be positive")
        fields["torso_size_m"] = size
    if {"front_hip_x_m", "rear_hip_x_m"} <= numbers.keys() and numbers[
        "front_hip_x_m"
    ] <= numbers["rear_hip_x_m"]:
        raise ValueError("Front hips must be ahead of rear hips")


def _quantity(value: object, unit: str, name: str) -> JsonObject:
    quantity = _keys(value, {"value", "unit"}, name)
    if quantity["unit"] != unit:
        raise ValueError(f"{name} requires {unit}")
    _number(quantity["value"], name, positive=True)
    return quantity


def _validate_linkage(link: JsonObject) -> None:
    _keys(
        link,
        {"L1", "L2", "A", "B", "ballscrew_travel_per_motor_turn", "x_offset"},
        "linkage",
    )
    for name in ("L1", "L2", "A", "B"):
        _number(link[name], name, positive=name in ("L1", "L2"))
    if _number(link["B"], "B") < 0:
        raise ValueError("Linkage B must be nonnegative")
    pitch = link["ballscrew_travel_per_motor_turn"]
    _quantity(pitch, "millimeters", "ballscrew_travel_per_motor_turn")
    offset = _keys(link["x_offset"], {"value", "unit"}, "x_offset")
    if offset["unit"] != "centimeters":
        raise ValueError("x_offset requires centimeters")
    _number(offset["value"], "x_offset")


def _reachable(link: JsonObject, low: float, high: float) -> None:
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
        raise ValueError("Unreachable or singular linkage within joint limits")
    # The inverse used for measured feedback selects one assembly branch.
    for degrees in (low, high):
        angle = math.radians(degrees)
        vertical = b - l1 * math.cos(angle)
        root = math.sqrt(l2**2 - vertical**2)
        slope = -l1 * math.cos(angle) - vertical * l1 * math.sin(angle) / root
        if abs(slope) < 1e-9 * max(1, l1):
            raise ValueError("Singular knee linkage at joint limit")
        horizontal = -l1 * math.sin(angle) + root
        distance = math.hypot(horizontal, b)
        if not distance or not math.isfinite(distance):
            raise ValueError("Invalid knee linkage assembly")
        cosine = (l1**2 + distance**2 - l2**2) / (2 * l1 * distance)
        if not math.isfinite(cosine) or abs(cosine) > 1 + 1e-10:
            raise ValueError("Unreachable knee linkage assembly")
        recovered = (
            math.degrees(
                math.atan2(b, horizontal) + math.acos(max(-1.0, min(1.0, cosine)))
            )
            - 90
        )
        if not math.isclose(recovered, degrees, rel_tol=0, abs_tol=1e-6):
            raise ValueError("Joint limits exceed the invertible knee linkage range")


def profile_hash(profile: JsonObject) -> str:
    return hashlib.sha256(
        json.dumps(
            profile, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def to_mapping(profile: JsonObject) -> MappingData:
    profile_joints = json_object(profile["joints"], "joints")
    joints = [json_object(profile_joints[name], "joints") for name in ACTION_NAMES]
    limits = [json_list(joint["limits_deg"], "limits_deg") for joint in joints]
    return {
        "actuator_names": [
            json_string(joint["actuator_name"], "actuator_name") for joint in joints
        ],
        "signs": [_number(joint["model_sign"], "Joint mapping") for joint in joints],
        "offsets_degrees": [
            _number(joint["model_offset_deg"], "Joint mapping") for joint in joints
        ],
        "minimum_degrees": [_number(limit[0], "Joint mapping") for limit in limits],
        "maximum_degrees": [_number(limit[1], "Joint mapping") for limit in limits],
    }


def resolve_profile(
    profile: str = "", calibration: str = "", resolved: str = ""
) -> JsonObject:
    if resolved:
        if profile or calibration:
            raise ValueError(
                "Use resolved robot_description or profile/calibration, not both"
            )
        return load_profile(json.loads(resolved))
    return load_profile(profile, calibration)


def resolve_mapping(
    mapping_file: str = "",
    profile: str = "",
    calibration: str = "",
    resolved: str = "",
) -> tuple[MappingData, JsonObject | None]:
    if mapping_file:
        if profile or calibration or resolved:
            raise ValueError("Legacy mapping_file cannot override a robot profile")
        return _mapping_data(_read(mapping_file)), None
    description = resolve_profile(profile, calibration, resolved)
    return to_mapping(description), description


def foundation_config(config: JsonObject, profile: JsonObject) -> JsonObject:
    """Project profile data into registered Foundation parsers, preserving order."""
    result = copy.deepcopy(json_object(profile.get("foundation", {}), "foundation"))
    if (config.keys() - {"robot_profile"}) & result.keys():
        raise ValueError("Foundation I/O must be defined once in the selected profile")
    result.update(copy.deepcopy(config))
    result.pop("robot_profile", None)
    for key in ("actuator_motion_profile", "odrive_motor", "actuator"):
        if key in result:
            raise ValueError(
                f"Hardware {key} must be defined in the robot profile only"
            )
    profiles, motors, actuators = {}, {}, {}
    transmissions = json_object(profile["transmissions"], "transmissions")
    can_bus = json_object(result.get("can_bus", {}), "can_bus")
    for raw_joint in json_object(profile["joints"], "joints").values():
        joint = json_object(raw_joint, "joints")
        name = joint["actuator_name"]
        mc = json_object(joint["mc"], "mc")
        if mc["bus"] not in can_bus:
            raise ValueError(f"Unknown CAN bus for {name}")
        transmission_name = json_string(joint["transmission"], "transmission")
        motion = copy.deepcopy(
            json_object(transmissions[transmission_name], "transmission")
        )
        motion.pop("model", None)
        limits = json_list(joint["limits_deg"], "limits_deg")
        if joint["screw_zero_offset_cm"] is not None:
            linkage = json_object(motion["ballscrew_linkage"], "linkage")
            linkage["x_offset"] = {
                "value": joint["screw_zero_offset_cm"],
                "unit": "centimeters",
            }
        motion["position_min"] = {"value": limits[0], "unit": "degrees"}
        motion["position_max"] = {"value": limits[1], "unit": "degrees"}
        profiles[name] = motion
        motors[name] = copy.deepcopy(mc)
        actuators[name] = {"motor": name, "profile": name}
    result.update(
        actuator_motion_profile=profiles, odrive_motor=motors, actuator=actuators
    )
    return result
