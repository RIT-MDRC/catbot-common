//! Firmware names are typed; wire numbers always come from the selected JSON.
use crate::{Result, check, expand, invalid, object, read, string};
use serde_json::Value;
use std::{collections::HashSet, path::Path};

pub const DEFAULT_PROTOCOL: &str =
    include_str!("../../../src/catbot_description/catbot_description/hardware_protocol.json");

macro_rules! group {
    ($kind:ident, $($name:ident => $wire:literal),+) => {
        #[derive(Clone, Copy, Debug, PartialEq, Eq)]
        pub enum $kind { $($name),+ }

        impl $kind {
            pub const ALL: &[Self] = &[$(Self::$name),+];

            #[must_use]
            pub fn name(self) -> &'static str {
                match self { $(Self::$name => $wire),+ }
            }

            /// # Errors
            /// Returns an error if the selected firmware has no byte code for this variant.
            pub fn code(self, protocol: &Value) -> Result<u8> {
                protocol[stringify!($kind)][self.name()]
                    .as_u64()
                    .and_then(|n| u8::try_from(n).ok())
                    .ok_or_else(|| invalid(stringify!($kind)))
            }
        }
    };
}
group!(MotorState,
    Undefined => "UNDEFINED",
    Idle => "IDLE",
    StartupSequence => "STARTUP_SEQUENCE",
    FullCalibrationSequence => "FULL_CALIBRATION_SEQUENCE",
    MotorCalibration => "MOTOR_CALIBRATION",
    EncoderIndexSearch => "ENCODER_INDEX_SEARCH",
    EncoderOffsetCalibration => "ENCODER_OFFSET_CALIBRATION",
    ClosedLoopControl => "CLOSED_LOOP_CONTROL",
    LockinSpin => "LOCKIN_SPIN",
    EncoderDirFind => "ENCODER_DIR_FIND",
    Homing => "HOMING",
    EncoderHallPolarityCalibration => "ENCODER_HALL_POLARITY_CALIBRATION",
    EncoderHallPhaseCalibration => "ENCODER_HALL_PHASE_CALIBRATION"
);
group!(InputMode,
    Inactive => "INACTIVE",
    Passthrough => "PASSTHROUGH",
    VelRamp => "VEL_RAMP",
    PosFilter => "POS_FILTER",
    MixChannels => "MIX_CHANNELS",
    TrapTraj => "TRAP_TRAJ",
    TorqueRamp => "TORQUE_RAMP",
    Mirror => "MIRROR",
    Tuning => "TUNING"
);
group!(ControlMode,
    VoltageControl => "VOLTAGE_CONTROL",
    TorqueControl => "TORQUE_CONTROL",
    VelocityControl => "VELOCITY_CONTROL",
    PositionControl => "POSITION_CONTROL"
);

/// # Errors
/// Rejects non-unique byte codes or an invalid CAN command layout.
pub fn validate_protocol(data: &Value) -> Result<u64> {
    for group in ["MotorState", "ControlMode", "InputMode"] {
        let entries = object(&data[group], group)?;
        check(!entries.is_empty(), group)?;
        let mut used = HashSet::new();
        for n in entries.values() {
            check(
                n.as_u64().is_some_and(|v| v <= 255 && used.insert(v)),
                group,
            )?;
        }
    }
    let bits = data["can_command_bits"]
        .as_u64()
        .filter(|n| (1..=10).contains(n))
        .ok_or_else(|| invalid("can_command_bits"))?;
    check(
        data["heartbeat_command"]
            .as_u64()
            .is_some_and(|n| n < (1 << bits)),
        "heartbeat_command",
    )?;
    Ok((1 << bits) - 1)
}
/// # Errors
/// Fails for unreadable or invalid protocol data or a missing configured DBC file.
pub fn load_protocol(path: &Path) -> Result<Value> {
    let path = expand(path);
    let mut data = read(&path)?;
    validate_protocol(&data)?;
    if let Some(dbc) = data.get("dbc_file") {
        let root = path
            .canonicalize()
            .map_err(|e| crate::Error::File(path, e))?;
        let file = root
            .parent()
            .ok_or_else(|| invalid("protocol path"))?
            .join(expand(Path::new(string(dbc, "dbc_file")?)));
        check(file.is_file(), "dbc_file")?;
        data["dbc_file"] = Value::from(file.to_string_lossy().as_ref());
    }
    Ok(data)
}
