//! ROS-independent description agreement with the Python Catbot package.
mod canonical;
mod profile;
pub mod protocol;
mod validate;

pub use canonical::profile_hash;
pub use profile::{
    foundation_config, load_profile, resolve_mapping, resolve_profile, to_mapping, validate_mapping,
};
use serde_json::{Map, Value};
use std::path::{Path, PathBuf};

pub const ACTION_NAMES: [&str; 12] = [
    "fl_hip_abduction",
    "fl_hip_flexion",
    "fl_knee",
    "fr_hip_abduction",
    "fr_hip_flexion",
    "fr_knee",
    "rl_hip_abduction",
    "rl_hip_flexion",
    "rl_knee",
    "rr_hip_abduction",
    "rr_hip_flexion",
    "rr_knee",
];
pub const HEARTBEAT_TIMEOUT_SECONDS: f64 = 0.5;
pub const COMMAND_TIMEOUT_SECONDS: f64 = 0.5;
pub const ACTION_TIMEOUT_SECONDS: f64 = 0.4;
pub const BODY_TIMEOUT_SECONDS: f64 = 0.5;
pub const PI_LEASE_TIMEOUT_SECONDS: f64 = 2.0;
pub const DEFAULT_MAPPING: &str =
    include_str!("../../../src/catbot_description/catbot_description/default_mapping.json");

#[derive(Debug, thiserror::Error)]
pub enum Error {
    #[error("invalid description: {0}")]
    Invalid(String),
    #[error("invalid JSON: {0}")]
    Json(#[from] serde_json::Error),
    #[error("cannot read {0}: {1}")]
    File(PathBuf, #[source] std::io::Error),
}
pub type Result<T> = std::result::Result<T, Error>;
type Object = Map<String, Value>;
fn invalid(field: &str) -> Error {
    Error::Invalid(field.to_owned())
}
fn check(ok: bool, field: &str) -> Result<()> {
    if ok { Ok(()) } else { Err(invalid(field)) }
}
fn object<'a>(v: &'a Value, key: &str) -> Result<&'a Object> {
    v.as_object().ok_or_else(|| invalid(key))
}
fn string<'a>(v: &'a Value, key: &str) -> Result<&'a str> {
    v.as_str().ok_or_else(|| invalid(key))
}
fn number(v: &Value, key: &str) -> Result<f64> {
    v.as_f64()
        .filter(|n| n.is_finite())
        .ok_or_else(|| invalid(key))
}
fn expand(path: &Path) -> PathBuf {
    if let (Ok(rest), Some(home)) = (path.strip_prefix("~"), std::env::var_os("HOME")) {
        return PathBuf::from(home).join(rest);
    }
    path.to_owned()
}
fn read(path: &Path) -> Result<Value> {
    let path = expand(path);
    let bytes = std::fs::read(&path).map_err(|e| Error::File(path, e))?;
    Ok(serde_json::from_slice(&bytes)?)
}
