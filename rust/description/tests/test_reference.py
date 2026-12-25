"""Emit independent Python reference traces for the Rust integration test."""

import copy
import json
import sys
from pathlib import Path

from catbot_description.profile import validate_mapping
from catbot_description.protocol import PROTOCOL, load_protocol
from mapping_fixture import mapping_values, profile_values

from catbot_description import (
    ACTION_NAMES,
    foundation_config,
    load_profile,
    profile_hash,
    timing,
    to_mapping,
)


def evaluate(case):
    if "mapping" in case:
        mapping = case["mapping"]
        validate_mapping(mapping)
        return {key: mapping[key] for key in mapping_values()}
    if "protocol" in case:
        path = Path(sys.argv[1]) / "protocol.json"
        path.write_text(json.dumps(case["protocol"]), encoding="utf-8")
        return load_protocol(path)
    profile = load_profile(case["profile"], case.get("calibration"))
    hardware = foundation_config(case["config"], profile)
    return {
        "profile": profile,
        "profile_hash": profile_hash(profile),
        "mapping": to_mapping(profile),
        "foundation": hardware,
        "device_order": list(hardware["actuator"]),
    }


def record(name, **case):
    if "profile" in case:
        case.setdefault("config", {"can_bus": {"fixture_bus": {}}})
    try:
        output = evaluate(case)
    except (ValueError, TypeError, KeyError, AttributeError):
        output = None
    sys.stdout.write(json.dumps([name, case, output], allow_nan=False) + "\n")


def traces():
    profile = profile_values()
    record("base", profile=profile)
    profile["name"] = "π 🐈\n"
    profile["joints"] = dict(reversed(profile["joints"].items()))
    record("reverse", profile=profile)
    record("conflict", profile=profile, config={"actuator": {}})
    record("missing bus", profile=profile, config={})
    record("unknown profile key", profile={**profile, "extra": True})
    for key, value in [
        ("model_offset_deg", 1e-5),
        ("model_sign", 1),
        ("screw_zero_offset_cm", 1),
    ]:
        record(
            key,
            profile=profile,
            calibration={"joints": {ACTION_NAMES[0]: {key: value}}},
        )
    for q in [[0, 0, 0, 0], [2, 0, 0, 0], [1, 2, 3, 4], [True, 0, 0, 0]]:
        record(
            str(q), profile=profile, calibration={"sensors": {"body_from_imu_wxyz": q}}
        )
    for key, value in [
        ("axisID", 1),
        ("bus", ""),
        ("input_mode", False),
        ("control_mode", -1),
    ]:
        broken = copy.deepcopy(profile)
        broken["joints"][ACTION_NAMES[0]]["mc"][key] = value
        record(key, profile=broken)
    geometry = {"upper_length_m": 1, "lower_length_m": 2}
    record("geometry", profile={**profile, "schema_version": 2, "geometry": geometry})
    model = {"a": 1e20, "b": {"ref": "a"}, "c": [1e-7, -0.0, 1e-4]}
    full = {**profile, "schema_version": 3, "model": model}
    record("model", profile=full)
    record(
        "negative friction", profile={**full, "world": {"ground_friction": [1, -1, 1]}}
    )
    model["a"] = {"ref": "b"}
    record("cycle", profile=full)
    motion = profile["transmissions"]["fixture"]
    del motion["motor_turns_per_actuator_turn"]
    motion["ballscrew_linkage"] = {
        "L1": 2,
        "L2": 3,
        "A": 1,
        "B": 2,
        "ballscrew_travel_per_motor_turn": {"value": 4, "unit": "millimeters"},
        "x_offset": {"value": 0, "unit": "centimeters"},
    }
    for joint in profile["joints"].values():
        joint["limits_deg"] = [-30, 45]
    patch = {"joints": {ACTION_NAMES[0]: {"screw_zero_offset_cm": 0.2}}}
    record("linkage", profile=profile, calibration=patch)
    profile["joints"][ACTION_NAMES[0]]["limits_deg"] = [-200, 200]
    record("singularity", profile=profile)
    for key, value in [
        ("extra", True),
        ("signs", [False] * 12),
        ("minimum_degrees", [180] * 12),
        ("actuator_names", ["a"] * 12),
        ("offsets_degrees", []),
    ]:
        record(key, mapping={**mapping_values(), key: value})
    record("protocol", protocol=PROTOCOL)
    for key, value in [
        ("extra", True),
        ("MotorState", {"a": 0, "b": 0}),
        ("InputMode", {"a": 256}),
        ("heartbeat_command", 32),
        ("can_command_bits", True),
        ("dbc_file", "missing.dbc"),
    ]:
        record(key, protocol={**PROTOCOL, key: value})


def main():
    constants = [
        getattr(timing, name)
        for name in sorted(vars(timing))
        if name.endswith("_SECONDS")
    ]
    sys.stdout.write(json.dumps(["constants", {}, [ACTION_NAMES, constants]]) + "\n")
    traces()


if __name__ == "__main__":
    main()
