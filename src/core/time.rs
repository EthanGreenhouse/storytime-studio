//! UTC time helpers.

use chrono::{DateTime, Utc};

/// UTC ISO-8601 with a `Z` suffix and second precision.
pub fn to_iso(dt: DateTime<Utc>) -> String {
    dt.format("%Y-%m-%dT%H:%M:%SZ").to_string()
}

/// ISO-8601 with microseconds when there are any (report timestamps).
pub fn to_iso_micros(dt: DateTime<Utc>) -> String {
    if dt.timestamp_subsec_micros() == 0 { to_iso(dt) } else { dt.format("%Y-%m-%dT%H:%M:%S%.6fZ").to_string() }
}
