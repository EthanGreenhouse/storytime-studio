//! Atomic JSON writing and validated reading. Files keep the exact layout earlier versions wrote (2-space indent, UTF-8,
//! `1.0` for whole floats).

use std::io::{self, Write};
use std::path::Path;

use serde::Serialize;
use serde_json::Value;
use serde_json::ser::{CompactFormatter, Formatter, PrettyFormatter};

use super::error::{Result, SvpError};
use super::num::float_repr;
use super::validate::{Model, parse_model};

/// Adds Python-style floats (and optionally `\uXXXX` escapes) to a serde_json formatter.
struct Style<F> {
    inner: F,
    ascii: bool,
}

impl<F: Formatter> Formatter for Style<F> {
    fn write_f64<W: ?Sized + Write>(&mut self, w: &mut W, value: f64) -> io::Result<()> {
        w.write_all(float_repr(value).as_bytes())
    }

    fn write_string_fragment<W: ?Sized + Write>(&mut self, w: &mut W, fragment: &str) -> io::Result<()> {
        if !self.ascii || fragment.is_ascii() {
            return w.write_all(fragment.as_bytes());
        }
        let mut units = [0u16; 2];
        for c in fragment.chars() {
            if c.is_ascii() {
                w.write_all(&[c as u8])?;
            } else {
                for u in c.encode_utf16(&mut units) {
                    write!(w, "\\u{u:04x}")?;
                }
            }
        }
        Ok(())
    }

    fn begin_array<W: ?Sized + Write>(&mut self, w: &mut W) -> io::Result<()> {
        self.inner.begin_array(w)
    }

    fn end_array<W: ?Sized + Write>(&mut self, w: &mut W) -> io::Result<()> {
        self.inner.end_array(w)
    }

    fn begin_array_value<W: ?Sized + Write>(&mut self, w: &mut W, first: bool) -> io::Result<()> {
        self.inner.begin_array_value(w, first)
    }

    fn end_array_value<W: ?Sized + Write>(&mut self, w: &mut W) -> io::Result<()> {
        self.inner.end_array_value(w)
    }

    fn begin_object<W: ?Sized + Write>(&mut self, w: &mut W) -> io::Result<()> {
        self.inner.begin_object(w)
    }

    fn end_object<W: ?Sized + Write>(&mut self, w: &mut W) -> io::Result<()> {
        self.inner.end_object(w)
    }

    fn begin_object_key<W: ?Sized + Write>(&mut self, w: &mut W, first: bool) -> io::Result<()> {
        self.inner.begin_object_key(w, first)
    }

    fn begin_object_value<W: ?Sized + Write>(&mut self, w: &mut W) -> io::Result<()> {
        self.inner.begin_object_value(w)
    }

    fn end_object_value<W: ?Sized + Write>(&mut self, w: &mut W) -> io::Result<()> {
        self.inner.end_object_value(w)
    }
}

fn dump<F: Formatter>(obj: &impl Serialize, inner: F, ascii: bool) -> String {
    let mut buf = Vec::new();
    let mut ser = serde_json::Serializer::with_formatter(&mut buf, Style { inner, ascii });
    obj.serialize(&mut ser).expect("plain data serializes");
    String::from_utf8(buf).expect("JSON is UTF-8")
}

/// Indented JSON, non-ASCII text kept as is.
pub fn to_json(obj: &impl Serialize) -> String {
    dump(obj, PrettyFormatter::with_indent(b"  "), false)
}

/// Indented JSON in plain ASCII (for terminals).
pub fn to_json_ascii(obj: &impl Serialize) -> String {
    dump(obj, PrettyFormatter::with_indent(b"  "), true)
}

/// JSON on one line without spaces.
pub fn to_json_compact(obj: &impl Serialize) -> String {
    dump(obj, CompactFormatter, true)
}

/// Write `obj` as JSON via `<name>.tmp` + rename, so a reader never sees half a file.
pub fn write_json_atomic(path: &Path, obj: &impl Serialize) -> Result<()> {
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)?;
    }
    let mut name = path.file_name().unwrap_or_default().to_os_string();
    name.push(".tmp");
    let tmp = path.with_file_name(name);
    let mut fh = std::fs::File::create(&tmp)?;
    fh.write_all(to_json(obj).as_bytes())?;
    fh.write_all(b"\n")?;
    fh.sync_all()?;
    drop(fh);
    // on Windows a virus scanner or viewer can hold the old file for a moment
    let attempts = if cfg!(windows) { 5 } else { 1 };
    for attempt in 1.. {
        match std::fs::rename(&tmp, path) {
            Err(e) if e.kind() == io::ErrorKind::PermissionDenied && attempt < attempts => {
                std::thread::sleep(std::time::Duration::from_millis(100));
            }
            done => return Ok(done?),
        }
    }
    unreachable!()
}

/// Load a JSON file.
pub fn read_json(path: &Path) -> Result<Value> {
    let bad = |e: String| SvpError::Permanent(format!("cannot read JSON from {}: {e}", path.display()));
    let text = std::fs::read_to_string(path).map_err(|e| bad(e.to_string()))?;
    serde_json::from_str(&text).map_err(|e| bad(e.to_string()))
}

/// Load and validate a JSON artifact; a permanent error (with the path) on any problem.
pub fn read_model<T: Model>(path: &Path) -> Result<T> {
    parse_model(&read_json(path)?)
        .map_err(|e| SvpError::Permanent(format!("{} failed {} validation: {}", path.display(), T::NAME, e.join("; "))))
}

/// Parse YAML into JSON values. Infinite floats become the strings `inf` / `-inf` (number fields accept those).
pub fn parse_yaml(text: &str) -> std::result::Result<Value, String> {
    use serde_yaml_ng::Value as Y;
    fn key(k: Y) -> std::result::Result<String, String> {
        match k {
            Y::String(s) => Ok(s),
            Y::Bool(b) => Ok(b.to_string()),
            Y::Number(n) => Ok(n.to_string()),
            _ => Err("mapping keys must be plain text".into()),
        }
    }
    fn conv(y: Y) -> std::result::Result<Value, String> {
        Ok(match y {
            Y::Null => Value::Null,
            Y::Bool(b) => Value::Bool(b),
            Y::Number(n) => {
                if let Some(i) = n.as_i64() {
                    i.into()
                } else if let Some(u) = n.as_u64() {
                    u.into()
                } else {
                    let f = n.as_f64().unwrap_or(f64::NAN);
                    serde_json::Number::from_f64(f).map_or_else(|| Value::String(float_repr(f)), Value::Number)
                }
            }
            Y::String(s) => Value::String(s),
            Y::Sequence(items) => Value::Array(items.into_iter().map(conv).collect::<std::result::Result<_, _>>()?),
            Y::Mapping(m) => {
                let mut out = serde_json::Map::new();
                for (k, v) in m {
                    out.insert(key(k)?, conv(v)?);
                }
                Value::Object(out)
            }
            Y::Tagged(t) => conv(t.value)?,
        })
    }
    let mut y: Y = serde_yaml_ng::from_str(text).map_err(|e| e.to_string())?;
    y.apply_merge().map_err(|e| e.to_string())?;
    conv(y)
}
