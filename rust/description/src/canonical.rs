//! Reproduce `json.dumps(sort_keys=True, separators=(",", ":"), ensure_ascii=True)`.
use serde_json::Value;
use sha2::{Digest, Sha256};

fn quoted(s: &str, out: &mut String) {
    out.push('"');
    for c in s.encode_utf16() {
        match c {
            34 | 92 => {
                out.push('\\');
                out.push(char::from(c.to_le_bytes()[0]));
            }
            8 => out.push_str("\\b"),
            9 => out.push_str("\\t"),
            10 => out.push_str("\\n"),
            12 => out.push_str("\\f"),
            13 => out.push_str("\\r"),
            32..=126 => out.push(char::from(c.to_le_bytes()[0])),
            _ => {
                out.push_str("\\u");
                for shift in [12, 8, 4, 0] {
                    let nibble = usize::from((c >> shift) & 15);
                    out.push(char::from(b"0123456789abcdef"[nibble]));
                }
            }
        }
    }
    out.push('"');
}

fn encode(v: &Value, out: &mut String) {
    match v {
        Value::Object(map) => {
            let mut keys: Vec<_> = map.keys().collect();
            keys.sort_unstable();
            out.push('{');
            for (i, k) in keys.into_iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                quoted(k, out);
                out.push(':');
                encode(&map[k], out);
            }
            out.push('}');
        }
        Value::Array(a) => {
            out.push('[');
            for (i, x) in a.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                encode(x, out);
            }
            out.push(']');
        }
        Value::String(s) => quoted(s, out),
        Value::Number(n) if n.is_f64() => {
            if let Some(f) = n.as_f64() {
                let mut buf = ryu::Buffer::new();
                let decimal = buf.format_finite(f);
                if let Some((mantissa, exp)) = decimal.split_once('e') {
                    let sign = if exp.starts_with('-') { '-' } else { '+' };
                    out.push_str(mantissa);
                    out.push('e');
                    out.push(sign);
                    let exponent = exp.trim_start_matches(['-', '+']);
                    if exponent.len() == 1 {
                        out.push('0');
                    }
                    out.push_str(exponent);
                } else if f != 0.0 && f.abs() < 1e-4 {
                    let digits = decimal
                        .trim_start_matches('-')
                        .trim_start_matches("0.")
                        .trim_start_matches('0');
                    if f < 0.0 {
                        out.push('-');
                    }
                    out.push_str(&digits[..1]);
                    if digits.len() > 1 {
                        out.push('.');
                        out.push_str(&digits[1..]);
                    }
                    out.push_str("e-05");
                } else {
                    out.push_str(decimal);
                }
            }
        }
        _ => out.push_str(&v.to_string()),
    }
}
#[must_use]
pub fn profile_hash(profile: &Value) -> String {
    let mut s = String::new();
    encode(profile, &mut s);
    format!("{:x}", Sha256::digest(s.as_bytes()))
}
