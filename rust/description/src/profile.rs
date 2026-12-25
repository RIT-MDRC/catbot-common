use crate::{
    ACTION_NAMES, Result, check, invalid, number, object, read, string,
    validate::{header, keys, reachable, sensors, transmission, vector},
};
use serde_json::{Value, json};
use std::collections::HashSet;
use std::path::Path;

fn overlay(base: &mut Value, patch: &Value) -> Result<()> {
    for (key, value) in object(patch, "calibration")? {
        let target = base.get_mut(key).ok_or_else(|| invalid(key))?;
        if target.is_object() {
            overlay(target, value)?;
        } else {
            *target = value.clone();
        }
    }
    Ok(())
}

/// # Errors
/// Rejects unknown calibration fields, malformed profiles and invalid hardware geometry.
pub fn load_profile(mut data: Value, calibration: Option<&Value>) -> Result<Value> {
    keys(&data["joints"], &ACTION_NAMES, &[], "joints")?;
    for name in ACTION_NAMES {
        let j = data["joints"][name]
            .as_object_mut()
            .ok_or_else(|| invalid(name))?;
        j.entry("screw_zero_offset_cm").or_insert(Value::Null);
    }
    if let Some(patch) = calibration {
        keys(patch, &[], &["joints", "sensors"], "calibration")?;
        if let Some(updates) = patch.get("joints") {
            for (key, j) in object(updates, "joints")? {
                keys(j, &[], &["model_offset_deg", "screw_zero_offset_cm"], key)?;
            }
        }
        overlay(&mut data, patch)?;
    }
    let version = header(&mut data)?;
    let transmissions = object(&data["transmissions"], "transmissions")?;
    check(!transmissions.is_empty(), "transmissions")?;
    for t in transmissions.values() {
        transmission(t, version)?;
    }
    let mut axes = HashSet::new();
    for name in ACTION_NAMES {
        let j = &data["joints"][name];
        keys(
            j,
            &[
                "actuator_name",
                "model_sign",
                "model_offset_deg",
                "limits_deg",
                "transmission",
                "mc",
                "screw_zero_offset_cm",
            ],
            &[],
            name,
        )?;
        let t = transmissions
            .get(string(&j["transmission"], "transmission")?)
            .ok_or_else(|| invalid("unknown transmission"))?;
        if !j["screw_zero_offset_cm"].is_null() {
            number(&j["screw_zero_offset_cm"], "screw_zero_offset_cm")?;
            check(t.get("ballscrew_linkage").is_some(), "screw offset")?;
        }
        if let Some(link) = t.get("ballscrew_linkage") {
            let limits = vector(&j["limits_deg"], 2, "limits_deg")?;
            reachable(link, limits[0], limits[1])?;
        }
        let mc = &j["mc"];
        keys(
            mc,
            &[
                "bus",
                "axisID",
                "controller_reboot_axis",
                "control_mode",
                "input_mode",
            ],
            &[],
            "mc",
        )?;
        let bus = string(&mc["bus"], "bus")?;
        check(!bus.is_empty(), "bus")?;
        for k in [
            "axisID",
            "controller_reboot_axis",
            "control_mode",
            "input_mode",
        ] {
            check(mc[k].is_u64(), k)?;
        }
        check(axes.insert((bus, mc["axisID"].as_u64())), "duplicate axis")?;
    }
    to_mapping(&data)?;
    sensors(&mut data["sensors"])?;
    Ok(data)
}

const COLUMNS: [&str; 5] = [
    "actuator_names",
    "signs",
    "offsets_degrees",
    "minimum_degrees",
    "maximum_degrees",
];
/// # Errors
/// Rejects duplicate or missing actuator names, invalid signs, offsets and limits.
pub fn validate_mapping(data: &Value) -> Result<Value> {
    let mut projected = json!({});
    for key in COLUMNS {
        let a = data[key]
            .as_array()
            .filter(|a| a.len() == ACTION_NAMES.len())
            .ok_or_else(|| invalid(key))?;
        projected[key] = Value::Array(a.clone());
    }
    let mut names = HashSet::new();
    for i in 0..ACTION_NAMES.len() {
        let name = string(&data["actuator_names"][i], "actuator_name")?;
        check(
            !name.trim().is_empty() && names.insert(name),
            "actuator_names",
        )?;
        // Direction is a discrete sign, so near-unit values must be rejected.
        let sign = number(&data["signs"][i], "signs")?;
        check(matches!(sign, -1.0 | 1.0), "signs")?;
        number(&data["offsets_degrees"][i], "offsets_degrees")?;
        check(
            number(&data["minimum_degrees"][i], "minimum")?
                < number(&data["maximum_degrees"][i], "maximum")?,
            "limits",
        )?;
    }
    Ok(projected)
}

/// # Errors
/// Fails if any required joint or mapping field is missing or invalid.
pub fn to_mapping(profile: &Value) -> Result<Value> {
    let mut columns: [Vec<Value>; 5] = Default::default();
    for name in ACTION_NAMES {
        let j = &profile["joints"][name];
        vector(&j["limits_deg"], 2, "limits_deg")?;
        for (col, value) in columns.iter_mut().zip([
            &j["actuator_name"],
            &j["model_sign"],
            &j["model_offset_deg"],
            &j["limits_deg"][0],
            &j["limits_deg"][1],
        ]) {
            col.push(value.clone());
        }
    }
    let mapping = Value::Object(
        COLUMNS
            .into_iter()
            .zip(columns)
            .map(|(k, v)| (k.to_owned(), Value::Array(v)))
            .collect(),
    );
    validate_mapping(&mapping)
}

/// # Errors
/// Rejects conflicting sources, unreadable files, invalid JSON and invalid profiles.
pub fn resolve_profile(profile: &str, calibration: &str, resolved: &str) -> Result<Value> {
    if !resolved.is_empty() {
        check(
            profile.is_empty() && calibration.is_empty(),
            "conflicting profile sources",
        )?;
        return load_profile(serde_json::from_str(resolved)?, None);
    }
    let path = if matches!(profile, "" | "default") {
        std::env::var("CATBOT_ROBOT_PROFILE")
            .unwrap_or_else(|_| "~/.config/catbot/robot.json".into())
    } else {
        profile.to_owned()
    };
    let overlay_data = (!calibration.is_empty())
        .then(|| read(Path::new(calibration)))
        .transpose()?;
    load_profile(read(Path::new(&path))?, overlay_data.as_ref())
}

/// # Errors
/// Rejects mixed legacy and profile sources or an invalid mapping or profile.
pub fn resolve_mapping(
    mapping_file: &str,
    profile: &str,
    calibration: &str,
    resolved: &str,
) -> Result<(Value, Option<Value>)> {
    if !mapping_file.is_empty() {
        check(
            profile.is_empty() && calibration.is_empty() && resolved.is_empty(),
            "conflicting mapping sources",
        )?;
        return Ok((validate_mapping(&read(Path::new(mapping_file))?)?, None));
    }
    let p = resolve_profile(profile, calibration, resolved)?;
    Ok((to_mapping(&p)?, Some(p)))
}

/// Project an already resolved profile without reordering devices.
/// # Errors
/// Fails for duplicate hardware definitions, unknown buses or invalid joint references.
pub fn foundation_config(config: &Value, profile: &Value) -> Result<Value> {
    let mut result = match profile.get("foundation") {
        Some(f) => object(f, "foundation")?.clone(),
        None => serde_json::Map::new(),
    };
    for (k, v) in object(config, "config")? {
        if k == "robot_profile" {
            continue;
        }
        check(
            !result.contains_key(k)
                && !matches!(
                    k.as_str(),
                    "actuator_motion_profile" | "odrive_motor" | "actuator"
                ),
            k,
        )?;
        result.insert(k.clone(), v.clone());
    }
    let mut motions = json!({});
    let mut motors = json!({});
    let mut actuators = json!({});
    for j in object(&profile["joints"], "joints")?.values() {
        let name = string(&j["actuator_name"], "actuator_name")?;
        let bus = string(&j["mc"]["bus"], "bus")?;
        check(
            result
                .get("can_bus")
                .and_then(Value::as_object)
                .is_some_and(|m| m.contains_key(bus)),
            bus,
        )?;
        let t = string(&j["transmission"], "transmission")?;
        let mut motion = object(&profile["transmissions"][t], t)?.clone();
        motion.shift_remove("model");
        if !j["screw_zero_offset_cm"].is_null() {
            let link = motion
                .get_mut("ballscrew_linkage")
                .and_then(Value::as_object_mut)
                .ok_or_else(|| invalid("linkage"))?;
            link.insert(
                "x_offset".into(),
                json!({"value":j["screw_zero_offset_cm"],"unit":"centimeters"}),
            );
        }
        for (i, k) in ["position_min", "position_max"].iter().enumerate() {
            motion.insert(
                (*k).to_string(),
                json!({"value":j["limits_deg"][i],"unit":"degrees"}),
            );
        }
        motions[name] = Value::Object(motion);
        motors[name] = j["mc"].clone();
        actuators[name] = json!({"motor":name,"profile":name});
    }
    result.insert("actuator_motion_profile".into(), motions);
    result.insert("odrive_motor".into(), motors);
    result.insert("actuator".into(), actuators);
    Ok(Value::Object(result))
}
