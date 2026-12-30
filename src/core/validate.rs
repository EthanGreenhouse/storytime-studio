//! Validation of JSON values into models: every problem is collected with its place (`shots.3.camera: ...`), so one pass
//! over a draft lists everything to fix. Numbers and booleans written as text are accepted.

use indexmap::IndexMap;
use serde_json::{Map, Value};

/// `(place, message)` pairs.
pub type Errors = Vec<(String, String)>;

/// A type that can be read from a JSON value.
pub trait Model: Sized {
    const NAME: &'static str;

    /// `None` exactly when something was added to `errors`.
    fn parse(value: &Value, loc: &str, errors: &mut Errors) -> Option<Self>;
}

/// Parse and validate; on failure the problems as `place: message` lines.
pub fn parse_model<T: Model>(value: &Value) -> Result<T, Vec<String>> {
    let mut errors = Errors::new();
    match T::parse(value, "", &mut errors) {
        Some(v) if errors.is_empty() => Ok(v),
        _ => Err(errors.into_iter().map(|(loc, msg)| if loc.is_empty() { msg } else { format!("{loc}: {msg}") }).collect()),
    }
}

fn join(loc: &str, name: &str) -> String {
    if loc.is_empty() { name.to_string() } else { format!("{loc}.{name}") }
}

fn plural(n: usize) -> &'static str {
    if n == 1 { "" } else { "s" }
}

/// Limits on a text field, in characters.
#[derive(Default, Clone, Copy)]
pub struct Text {
    pub min: usize,
    pub max: Option<usize>,
}

/// Limits on a number field.
#[derive(Default, Clone, Copy)]
pub struct Range {
    pub ge: Option<f64>,
    pub le: Option<f64>,
    pub gt: Option<f64>,
}

impl Range {
    pub const ANY: Range = Range { ge: None, le: None, gt: None };

    pub const fn between(lo: f64, hi: f64) -> Range {
        Range { ge: Some(lo), le: Some(hi), gt: None }
    }

    pub const fn at_least(lo: f64) -> Range {
        Range { ge: Some(lo), le: None, gt: None }
    }

    fn problem(self, x: f64) -> Option<String> {
        if let Some(b) = self.ge.filter(|b| x < *b || x.is_nan()) {
            return Some(format!("Input should be greater than or equal to {b}"));
        }
        if let Some(b) = self.le.filter(|b| x > *b || x.is_nan()) {
            return Some(format!("Input should be less than or equal to {b}"));
        }
        self.gt.filter(|b| x <= *b || x.is_nan()).map(|b| format!("Input should be greater than {b}"))
    }
}

/// Limits on a list's length.
#[derive(Default, Clone, Copy)]
pub struct Len {
    pub min: usize,
    pub max: Option<usize>,
}

impl Len {
    pub const ANY: Len = Len { min: 0, max: None };
}

pub fn as_str(v: &Value) -> Result<String, String> {
    v.as_str().map(str::to_string).ok_or_else(|| "Input should be a valid string".into())
}

pub fn as_float(v: &Value) -> Result<f64, String> {
    match v {
        Value::Number(n) => Ok(n.as_f64().unwrap_or(f64::NAN)),
        Value::Bool(b) => Ok(f64::from(u8::from(*b))),
        Value::String(s) => s
            .trim()
            .parse()
            .map_err(|_| "Input should be a valid number, unable to parse string as a number".to_string()),
        _ => Err("Input should be a valid number".into()),
    }
}

pub fn as_int(v: &Value) -> Result<i64, String> {
    let whole = |f: f64| {
        if f.fract() == 0.0 && f.abs() < 9e18 {
            Ok(f as i64)
        } else {
            Err("Input should be a valid integer, got a number with a fractional part".to_string())
        }
    };
    match v {
        Value::Number(n) => n.as_i64().map_or_else(|| whole(n.as_f64().unwrap_or(f64::NAN)), Ok),
        Value::Bool(b) => Ok(i64::from(*b)),
        Value::String(s) => {
            let t = s.trim();
            let t = t.split_once('.').filter(|(_, f)| f.bytes().all(|b| b == b'0')).map_or(t, |(w, _)| w);
            t.parse().map_err(|_| "Input should be a valid integer, unable to parse string as an integer".to_string())
        }
        _ => Err("Input should be a valid integer".into()),
    }
}

pub fn as_bool(v: &Value) -> Result<bool, String> {
    let unclear = || "Input should be a valid boolean, unable to interpret input".to_string();
    match v {
        Value::Bool(b) => Ok(*b),
        Value::Number(n) => match n.as_f64() {
            Some(0.0) => Ok(false),
            Some(1.0) => Ok(true),
            Some(x) if x.fract() != 0.0 => Err("Input should be a valid boolean".into()),
            _ => Err(unclear()),
        },
        Value::String(s) => match s.to_ascii_lowercase().as_str() {
            "1" | "true" | "t" | "yes" | "y" | "on" => Ok(true),
            "0" | "false" | "f" | "no" | "n" | "off" => Ok(false),
            _ => Err(unclear()),
        },
        _ => Err("Input should be a valid boolean".into()),
    }
}

/// Reads the fields of one JSON object, in order, collecting problems.
pub struct Fields<'a> {
    map: &'a Map<String, Value>,
    loc: String,
    errors: &'a mut Errors,
    start: usize,
    known: Vec<&'static str>,
}

impl<'a> Fields<'a> {
    /// `None` (with an error) when `value` is not an object.
    pub fn open(value: &'a Value, loc: &str, errors: &'a mut Errors, name: &str) -> Option<Self> {
        let Some(map) = value.as_object() else {
            errors.push((loc.to_string(), format!("Input should be a valid dictionary or instance of {name}")));
            return None;
        };
        Some(Self { map, loc: loc.to_string(), start: errors.len(), errors, known: Vec::new() })
    }

    fn get(&mut self, name: &'static str) -> Option<&'a Value> {
        self.known.push(name);
        self.map.get(name)
    }

    fn fail(&mut self, name: &str, msg: String) {
        self.errors.push((join(&self.loc, name), msg));
    }

    /// A required field, or its default when it may be left out.
    fn field<T: Default>(&mut self, name: &'static str, default: Option<T>, f: impl Fn(&Value) -> Result<T, String>) -> T {
        match self.get(name) {
            None => default.unwrap_or_else(|| {
                self.fail(name, "Field required".into());
                T::default()
            }),
            Some(v) => f(v).unwrap_or_else(|msg| {
                self.fail(name, msg);
                T::default()
            }),
        }
    }

    pub fn text(&mut self, name: &'static str, limits: Text) -> String {
        self.field(name, None, |v| check_text(v, limits))
    }

    pub fn text_or(&mut self, name: &'static str, default: &str, limits: Text) -> String {
        self.field(name, Some(default.to_string()), |v| check_text(v, limits))
    }

    pub fn str(&mut self, name: &'static str) -> String {
        self.text(name, Text::default())
    }

    pub fn str_or(&mut self, name: &'static str, default: &str) -> String {
        self.text_or(name, default, Text::default())
    }

    /// Text or null; null when left out.
    pub fn opt_text(&mut self, name: &'static str, limits: Text) -> Option<String> {
        self.field(name, Some(None), |v| if v.is_null() { Ok(None) } else { check_text(v, limits).map(Some) })
    }

    /// One of `allowed`.
    pub fn literal(&mut self, name: &'static str, default: &str, allowed: &[&str]) -> String {
        self.field(name, Some(default.to_string()), |v| match v.as_str().filter(|s| allowed.contains(s)) {
            Some(s) => Ok(s.to_string()),
            None => {
                let q: Vec<String> = allowed.iter().map(|a| format!("'{a}'")).collect();
                let list = match q.split_last() {
                    Some((last, rest)) if !rest.is_empty() => format!("{} or {last}", rest.join(", ")),
                    _ => q.concat(),
                };
                Err(format!("Input should be {list}"))
            }
        })
    }

    /// Text that must match a pattern given as a check.
    pub fn matching(&mut self, name: &'static str, pattern: &str, ok: impl Fn(&str) -> bool) -> String {
        self.field(name, None, |v| {
            let s = as_str(v)?;
            if ok(&s) { Ok(s) } else { Err(format!("String should match pattern '{pattern}'")) }
        })
    }

    pub fn float(&mut self, name: &'static str, default: Option<f64>, range: Range) -> f64 {
        self.field(name, default, |v| {
            let x = as_float(v)?;
            range.problem(x).map_or(Ok(x), Err)
        })
    }

    pub fn int(&mut self, name: &'static str, default: Option<i64>, range: Range) -> i64 {
        self.field(name, default, |v| {
            let x = as_int(v)?;
            range.problem(x as f64).map_or(Ok(x), Err)
        })
    }

    pub fn opt_float(&mut self, name: &'static str) -> Option<f64> {
        self.field(name, Some(None), |v| if v.is_null() { Ok(None) } else { as_float(v).map(Some) })
    }

    pub fn opt_int(&mut self, name: &'static str, range: Range) -> Option<i64> {
        self.field(name, Some(None), |v| {
            if v.is_null() {
                return Ok(None);
            }
            let x = as_int(v)?;
            range.problem(x as f64).map_or(Ok(Some(x)), Err)
        })
    }

    pub fn bool_or(&mut self, name: &'static str, default: bool) -> bool {
        self.field(name, Some(default), as_bool)
    }

    fn list_with<T>(
        &mut self, name: &'static str, required: bool, len: Len, item: impl Fn(&Value, &str, &mut Errors) -> Option<T>,
    ) -> Vec<T> {
        let Some(v) = self.get(name) else {
            if required {
                self.fail(name, "Field required".into());
            }
            return Vec::new();
        };
        let Some(items) = v.as_array() else {
            self.fail(name, "Input should be a valid list".into());
            return Vec::new();
        };
        let n = items.len();
        if let Some(max) = len.max.filter(|max| n > *max) {
            self.fail(name, format!("List should have at most {max} item{} after validation, not {n}", plural(max)));
            return Vec::new();
        }
        if n < len.min {
            self.fail(name, format!("List should have at least {} item{} after validation, not {n}", len.min, plural(len.min)));
            return Vec::new();
        }
        let loc = join(&self.loc, name);
        items.iter().enumerate().filter_map(|(i, v)| item(v, &format!("{loc}.{i}"), self.errors)).collect()
    }

    pub fn list<T: Model>(&mut self, name: &'static str, required: bool, len: Len) -> Vec<T> {
        self.list_with(name, required, len, T::parse)
    }

    pub fn strings(&mut self, name: &'static str, required: bool, len: Len) -> Vec<String> {
        self.list_with(name, required, len, |v, loc, e| as_str(v).map_err(|m| e.push((loc.into(), m))).ok())
    }

    pub fn ints(&mut self, name: &'static str, required: bool, len: Len) -> Vec<i64> {
        self.list_with(name, required, len, |v, loc, e| as_int(v).map_err(|m| e.push((loc.into(), m))).ok())
    }

    /// A required nested model.
    pub fn model<T: Model>(&mut self, name: &'static str) -> Option<T> {
        match self.get(name) {
            Some(v) => T::parse(v, &join(&self.loc, name), self.errors),
            None => {
                self.fail(name, "Field required".into());
                None
            }
        }
    }

    /// A nested model that may be left out (`null_ok`: or null).
    pub fn opt_model<T: Model>(&mut self, name: &'static str, null_ok: bool) -> Option<T> {
        match self.get(name) {
            Some(v) if !(null_ok && v.is_null()) => T::parse(v, &join(&self.loc, name), self.errors),
            _ => None,
        }
    }

    pub fn map<T>(&mut self, name: &'static str, item: impl Fn(&Value, &str, &mut Errors) -> Option<T>) -> IndexMap<String, T> {
        let Some(v) = self.get(name) else { return IndexMap::new() };
        let Some(m) = v.as_object() else {
            self.fail(name, "Input should be a valid dictionary".into());
            return IndexMap::new();
        };
        let loc = join(&self.loc, name);
        m.iter().filter_map(|(k, v)| Some((k.clone(), item(v, &format!("{loc}.{k}"), self.errors)?))).collect()
    }

    /// Report every key that was not read.
    pub fn no_extras(&mut self) {
        for k in self.map.keys().filter(|k| !self.known.contains(&k.as_str())) {
            self.errors.push((join(&self.loc, k), "Extra inputs are not permitted".into()));
        }
    }

    /// Finish: run the whole-object `check` when every field was fine, then hand out `value`.
    pub fn done<T>(self, value: impl FnOnce() -> T, check: impl FnOnce(&T) -> Result<(), String>) -> Option<T> {
        if self.errors.len() > self.start {
            return None;
        }
        let value = value();
        match check(&value) {
            Ok(()) => Some(value),
            Err(msg) => {
                self.errors.push((self.loc, msg));
                None
            }
        }
    }
}

fn check_text(v: &Value, limits: Text) -> Result<String, String> {
    let s = as_str(v)?;
    let n = s.chars().count();
    if n < limits.min {
        return Err(format!("String should have at least {} character{}", limits.min, plural(limits.min)));
    }
    if let Some(max) = limits.max.filter(|m| n > *m) {
        return Err(format!("String should have at most {max} character{}", plural(max)));
    }
    Ok(s)
}
