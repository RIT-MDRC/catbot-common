use catbot_description::{self as desc, protocol};
use serde_json::{Value, json};
use std::{error::Error, fs, path::Path, process::Command};

fn replay(dir: &Path, name: &str, case: &Value) -> desc::Result<Value> {
    if name == "constants" {
        return Ok(json!([
            desc::ACTION_NAMES,
            [
                desc::ACTION_TIMEOUT_SECONDS,
                desc::BODY_TIMEOUT_SECONDS,
                desc::COMMAND_TIMEOUT_SECONDS,
                desc::HEARTBEAT_TIMEOUT_SECONDS,
                desc::PI_LEASE_TIMEOUT_SECONDS
            ]
        ]));
    }
    if let Some(mapping) = case.get("mapping") {
        return desc::validate_mapping(mapping);
    }
    if let Some(protocol) = case.get("protocol") {
        let path = dir.join("protocol.json");
        fs::write(&path, protocol.to_string()).map_err(|e| desc::Error::File(path.clone(), e))?;
        return protocol::load_protocol(&path);
    }
    let profile = desc::load_profile(case["profile"].clone(), case.get("calibration"))?;
    let (mapping, resolved) = desc::resolve_mapping("", "", "", &profile.to_string())?;
    let hardware = desc::foundation_config(&case["config"], &profile)?;
    let order: Vec<_> = hardware["actuator"]
        .as_object()
        .into_iter()
        .flat_map(|m| m.keys())
        .collect();
    Ok(
        json!({"profile":resolved,"profile_hash":desc::profile_hash(&profile),"mapping":mapping,"foundation":hardware,"device_order":order}),
    )
}

fn difference(a: &Value, b: &Value, path: &str) -> Option<String> {
    if a == b {
        return None;
    }
    if let (Some(x), Some(y)) = (a.as_object(), b.as_object()) {
        for k in x.keys().chain(y.keys()) {
            if x.contains_key(k) != y.contains_key(k) {
                return Some(format!("{path}.{k}"));
            }
            if let Some(diff) = difference(&x[k], &y[k], &format!("{path}.{k}")) {
                return Some(diff);
            }
        }
    }
    if let (Some(x), Some(y)) = (a.as_array(), b.as_array()) {
        for (i, (u, v)) in x.iter().zip(y).enumerate() {
            if let Some(diff) = difference(u, v, &format!("{path}[{i}]")) {
                return Some(diff);
            }
        }
    }
    Some(format!("{path}: Python {a}, Rust {b}"))
}

#[test]
fn catches_action_order_and_hash_drift() {
    let a = json!({"names":["a","b"],"hash":"x"});
    let mut b = a.clone();
    b["names"][0] = json!("b");
    assert!(difference(&a, &b, "trace").is_some_and(|d| d.starts_with("trace.names[0]")));
    let mut b = a.clone();
    b["hash"] = json!("y");
    assert!(difference(&a, &b, "trace").is_some_and(|d| d.starts_with("trace.hash")));
}

#[test]
fn replay_python() -> Result<(), Box<dyn Error>> {
    let dir = std::env::temp_dir().join(format!("catbot-parity-{}", std::process::id()));
    fs::create_dir(&dir)?;
    let python = Command::new("python3")
        .env(
            "PYTHONPATH",
            "../../src/catbot_description:../../src/catbot_description/test",
        )
        .env_remove("CATBOT_PROTOCOL_CONFIG")
        .arg("tests/test_reference.py")
        .arg(&dir)
        .output()?;
    assert!(
        python.status.success(),
        "{}",
        String::from_utf8_lossy(&python.stderr)
    );
    let mut labels = Vec::new();
    for line in std::str::from_utf8(&python.stdout)?.lines() {
        let (name, case, expected): (String, Value, Value) = serde_json::from_str(line)?;
        let actual = match replay(&dir, &name, &case) {
            Ok(v) => v,
            Err(desc::Error::Invalid(_)) if expected.is_null() => Value::Null,
            Err(e) => return Err(format!("{name}: {e}").into()),
        };
        if let Some(diff) = difference(&expected, &actual, &name) {
            return Err(diff.into());
        }
        if name == "base" || name == "linkage" {
            assert!(!actual.is_null());
        }
        labels.push(name);
    }
    fs::remove_dir_all(dir)?;
    for label in [
        "base",
        "geometry",
        "model",
        "linkage",
        "cycle",
        "protocol",
        "constants",
    ] {
        assert!(labels.iter().any(|s| s == label));
    }
    Ok(())
}

#[test]
fn enum_codes_and_bundled_mapping() -> Result<(), Box<dyn Error>> {
    let data: Value = serde_json::from_str(protocol::DEFAULT_PROTOCOL)?;
    let mask = protocol::validate_protocol(&data)?;
    assert!(
        data["heartbeat_command"]
            .as_u64()
            .is_some_and(|v| v <= mask)
    );
    macro_rules! verify {
        ($kind:ident) => {
            assert_eq!(
                protocol::$kind::ALL.len(),
                data[stringify!($kind)].as_object().map_or(0, |m| m.len())
            );
            for variant in protocol::$kind::ALL {
                assert_eq!(
                    data[stringify!($kind)][variant.name()],
                    variant.code(&data)?
                );
            }
        };
    }
    verify!(MotorState);
    verify!(InputMode);
    verify!(ControlMode);
    let path = "../../src/catbot_description/catbot_description/default_mapping.json";
    let (mapping, profile) = desc::resolve_mapping(path, "", "", "")?;
    assert!(profile.is_none());
    assert_eq!(
        mapping,
        serde_json::from_str::<Value>(desc::DEFAULT_MAPPING)?
    );
    assert!(desc::resolve_mapping(path, "profile", "", "").is_err());
    assert!(desc::resolve_profile("profile", "", "{}").is_err());
    Ok(())
}

#[test]
fn missing_or_invalid_firmware_codes_are_not_defaults() {
    let data = json!({"MotorState":{"IDLE":256},"InputMode":{"INACTIVE":-1}});
    assert!(protocol::MotorState::Idle.code(&data).is_err());
    assert!(protocol::InputMode::Inactive.code(&data).is_err());
    assert!(protocol::ControlMode::PositionControl.code(&data).is_err());
    assert!(protocol::load_protocol(Path::new("tests/absent-protocol.json")).is_err());
}

#[test]
fn reject_incomplete_linkage_projection() {
    let profile = json!({"transmissions":{"direct":{}},"joints":{
        "hip":{"actuator_name":"front","mc":{"bus":"bus"},"transmission":"direct","screw_zero_offset_cm":1}
    }});
    assert!(
        matches!(desc::foundation_config(&json!({"can_bus":{"bus":{}}}),&profile),
        Err(desc::Error::Invalid(key)) if key=="linkage")
    );
}

#[test]
fn file_resolution() -> Result<(), Box<dyn Error>> {
    // Exercise the default lookup in an isolated child without changing a
    // process-wide variable or reading a developer's deployed configuration.
    if std::env::var_os("CATBOT_TEST_HOME").is_some() {
        let (_, Some(profile)) = desc::resolve_mapping("", "default", "~/offset.json", "")? else {
            return Err("expected a resolved profile".into());
        };
        assert_eq!(profile["joints"]["fl_knee"]["model_offset_deg"], 12);
        assert!(matches!(
            desc::resolve_profile("absent.json", "", ""),
            Err(desc::Error::File(..))
        ));
        assert!(matches!(
            desc::resolve_profile("", "", "{"),
            Err(desc::Error::Json(_))
        ));
        return Ok(());
    }
    let home = std::env::temp_dir().join(format!("catbot-home-{}", std::process::id()));
    let config = home.join(".config/catbot");
    fs::create_dir_all(&config)?;
    let profile = Command::new("python3")
        .env(
            "PYTHONPATH",
            "../../src/catbot_description:../../src/catbot_description/test",
        )
        .args([
            "-c",
            "import json, mapping_fixture; print(json.dumps(mapping_fixture.profile_values()))",
        ])
        .output()?;
    assert!(profile.status.success());
    fs::write(config.join("robot.json"), profile.stdout)?;
    fs::write(
        home.join("offset.json"),
        r#"{"joints":{"fl_knee":{"model_offset_deg":12}}}"#,
    )?;
    let status = Command::new(std::env::current_exe()?)
        .args(["--exact", "file_resolution"])
        .env_remove("CATBOT_ROBOT_PROFILE")
        .env("HOME", &home)
        .env("CATBOT_TEST_HOME", &home)
        .status()?;
    fs::remove_dir_all(home)?;
    assert!(status.success());
    Ok(())
}
