use crate::{Object, Result, check, invalid, number, object, string};
use serde_json::Value;
use std::collections::HashSet;

pub fn keys<'a>(
    v: &'a Value,
    required: &[&str],
    optional: &[&str],
    label: &str,
) -> Result<&'a Object> {
    let m = object(v, label)?;
    check(
        required.iter().all(|k| m.contains_key(*k))
            && m.keys()
                .all(|k| required.contains(&k.as_str()) || optional.contains(&k.as_str())),
        label,
    )?;
    Ok(m)
}
pub fn vector(v: &Value, size: usize, label: &str) -> Result<Vec<f64>> {
    let a = v
        .as_array()
        .filter(|a| a.len() == size)
        .ok_or_else(|| invalid(label))?;
    a.iter().map(|x| number(x, label)).collect()
}
fn positive(v: &Value, key: &str) -> Result<()> {
    check(number(v, key)? > 0., key)
}
fn quantity(v: &Value, unit: &str) -> Result<()> {
    keys(v, &["value", "unit"], &[], unit)?;
    check(v["unit"] == unit, unit)?;
    let n = number(&v["value"], unit)?;
    check(unit == "centimeters" || n > 0., unit)
}
pub fn transmission(t: &Value, version: u64) -> Result<()> {
    let link = t.get("ballscrew_linkage");
    let kind = if link.is_some() {
        "ballscrew_linkage"
    } else {
        "motor_turns_per_actuator_turn"
    };
    keys(
        t,
        &[
            kind,
            "inverted",
            "trajectory_velocity",
            "trajectory_acceleration",
        ],
        &["model"],
        "transmission",
    )?;
    check(t["inverted"].is_boolean(), "inverted")?;
    quantity(&t["trajectory_velocity"], "motor_turns_per_second")?;
    quantity(
        &t["trajectory_acceleration"],
        "motor_turns_per_second_squared",
    )?;
    if let Some(m) = t.get("model") {
        check(version == 2, "transmission model")?;
        for (k, v) in keys(
            m,
            &[],
            &[
                "joint_stiffness_nm_per_rad",
                "joint_damping_nms_per_rad",
                "backlash_deg",
            ],
            "transmission model",
        )? {
            let n = number(v, k)?;
            check(n >= 0. && (k != "joint_stiffness_nm_per_rad" || n > 0.), k)?;
        }
    }
    if let Some(l) = link {
        keys(
            l,
            &[
                "L1",
                "L2",
                "A",
                "B",
                "ballscrew_travel_per_motor_turn",
                "x_offset",
            ],
            &[],
            "linkage",
        )?;
        for k in ["L1", "L2"] {
            positive(&l[k], k)?;
        }
        number(&l["A"], "A")?;
        check(number(&l["B"], "B")? >= 0., "B")?;
        quantity(&l["ballscrew_travel_per_motor_turn"], "millimeters")?;
        quantity(&l["x_offset"], "centimeters")
    } else {
        positive(&t[kind], kind)
    }
}

// Profile validity only. Foundation owns the actual motor conversion.
pub fn reachable(link: &Value, low: f64, high: f64) -> Result<()> {
    let (length_one, length_two, offset) = (
        number(&link["L1"], "L1")?,
        number(&link["L2"], "L2")?,
        number(&link["B"], "B")?,
    );
    let (lo, hi) = (low.to_radians(), high.to_radians());
    let valid = |cos: f64| (offset - length_one * cos).abs() < length_two;
    let first = (low / 180.).ceil();
    if first * 180. <= high {
        check(
            valid((first * std::f64::consts::PI).cos()),
            "linkage extremum",
        )?;
    }
    if (first + 1.) * 180. <= high {
        check(valid(1.) && valid(-1.), "linkage extrema")?;
    }
    for angle in [lo, hi] {
        check(valid(angle.cos()), "unreachable linkage")?;
        let vertical = offset - length_one * angle.cos();
        let root = (length_two * length_two - vertical * vertical).sqrt();
        let slope = -length_one * angle.cos() - vertical * length_one * angle.sin() / root;
        check(slope.abs() >= 1e-9 * length_one.max(1.), "singular linkage")?;
        let horizontal = root - length_one * angle.sin();
        let distance = horizontal.hypot(offset);
        let cos = (length_one * length_one + distance * distance - length_two * length_two)
            / (2. * length_one * distance);
        check(
            distance.is_finite() && cos.abs() <= 1. + 1e-10,
            "linkage assembly",
        )?;
        let degrees = (offset.atan2(horizontal) + cos.clamp(-1., 1.).acos()).to_degrees() - 90.;
        check(
            (degrees - angle.to_degrees()).abs() <= 1e-6,
            "linkage branch",
        )?;
    }
    Ok(())
}

fn model(v: &mut Value) -> Result<()> {
    let m = v
        .as_object_mut()
        .filter(|m| !m.is_empty())
        .ok_or_else(|| invalid("model"))?;
    for name in m.keys().cloned().collect::<Vec<_>>() {
        let mut seen = HashSet::new();
        let mut item = &m[&name];
        while item.is_object() {
            keys(item, &["ref"], &[], "model reference")?;
            let key = string(&item["ref"], "ref")?;
            check(seen.insert(key), "cyclic model reference")?;
            item = m.get(key).ok_or_else(|| invalid(key))?;
        }
        if let Some(a) = item.as_array() {
            for x in a {
                number(x, &name)?;
            }
        } else if !item.is_boolean() {
            number(item, &name)?;
        }
        m.insert(name, item.clone());
    }
    Ok(())
}

fn geometry(v: &mut Value) -> Result<()> {
    keys(
        v,
        &["upper_length_m", "lower_length_m"],
        &[
            "hip_y_m",
            "torso_mass_kg",
            "upper_radius_m",
            "lower_radius_m",
            "foot_radius_m",
            "front_hip_x_m",
            "rear_hip_x_m",
            "hip_z_m",
            "torso_size_m",
        ],
        "geometry",
    )?;
    let Value::Object(fields) = v else {
        return Err(invalid("geometry"));
    };
    for (k, x) in fields {
        if k == "torso_size_m" {
            check(vector(x, 3, k)?.iter().all(|n| *n > 0.), k)?;
        } else {
            let n = number(x, k)?;
            check(
                matches!(k.as_str(), "front_hip_x_m" | "rear_hip_x_m" | "hip_z_m") || n > 0.,
                k,
            )?;
            *x = Value::from(n);
        }
    }
    if let (Some(front), Some(rear)) = (v.get("front_hip_x_m"), v.get("rear_hip_x_m")) {
        check(number(front, "front")? > number(rear, "rear")?, "hip order")?;
    }
    Ok(())
}
pub fn header(v: &mut Value) -> Result<u64> {
    let version = v["schema_version"]
        .as_u64()
        .ok_or_else(|| invalid("schema_version"))?;
    let extra: &[&str] = match version {
        1 => &["foundation"],
        2 => &["foundation", "geometry"],
        3 => &["foundation", "model", "world"],
        _ => return Err(invalid("schema_version")),
    };
    keys(
        v,
        &[
            "schema_version",
            "name",
            "transmissions",
            "joints",
            "sensors",
        ],
        extra,
        "profile",
    )?;
    check(!string(&v["name"], "name")?.trim().is_empty(), "name")?;
    if version == 2 {
        geometry(&mut v["geometry"])?;
    }
    if version == 3 {
        model(&mut v["model"])?;
    }
    if let Some(f) = v.get("foundation") {
        keys(f, &[], &["can_bus", "smbus2"], "foundation")?;
    }
    if let Some(w) = v.get("world") {
        for (k, x) in keys(
            w,
            &[],
            &[
                "timestep_seconds",
                "gravity_mps2",
                "ground_friction",
                "ground_half_size_m",
                "initial_body_position_m",
            ],
            "world",
        )? {
            if k == "timestep_seconds" {
                positive(x, k)?;
                continue;
            }
            for n in vector(x, 3, k)? {
                check(
                    (k != "ground_friction" || n >= 0.) && (k != "ground_half_size_m" || n > 0.),
                    k,
                )?;
            }
        }
    }
    Ok(version)
}

// Accumulate scaled squared components and their rounding residuals. Chaining
// binary hypot rounds intermediate norms and can change the profile hash.
fn quaternion_norm(q: &[f64]) -> f64 {
    let max = q.iter().map(|x| x.abs()).fold(0., f64::max);
    if max == 0. {
        return 0.;
    }
    let scale = f64::from_bits(max.to_bits() & (0x7ff_u64 << 52)).max(f64::MIN_POSITIVE);
    let mut sum = 0.;
    let mut residual = 0.;
    for component in q {
        let x = component / scale;
        let square = x * x;
        let next = sum + square;
        residual += x.mul_add(x, -square)
            + if sum >= square {
                (sum - next) + square
            } else {
                (square - next) + sum
            };
        sum = next;
    }
    let root = sum.sqrt();
    (root + (root.mul_add(-root, sum) + residual) / (2. * root)) * scale
}

pub fn sensors(s: &mut Value) -> Result<()> {
    keys(
        s,
        &[
            "body_to_camera_xyz",
            "body_from_camera_wxyz",
            "body_from_imu_wxyz",
            "imu_includes_gravity",
        ],
        &[],
        "sensors",
    )?;
    check(
        s["imu_includes_gravity"].is_boolean(),
        "imu_includes_gravity",
    )?;
    vector(&s["body_to_camera_xyz"], 3, "body_to_camera_xyz")?;
    for k in ["body_from_camera_wxyz", "body_from_imu_wxyz"] {
        let q = vector(&s[k], 4, k)?;
        let norm = quaternion_norm(&q);
        check(norm.is_finite() && norm >= 1e-6, k)?;
        if (norm - 1.).abs() > 1e-12 {
            s[k] = Value::from(q.iter().map(|v| v / norm).collect::<Vec<_>>());
        }
    }
    Ok(())
}
