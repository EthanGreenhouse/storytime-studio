//! Number and string formatting that matches the files and prompts earlier versions wrote (Python conventions).

/// Round to `digits` decimals, ties on the exact binary value to even.
pub fn round_to(x: f64, digits: usize) -> f64 {
    if !x.is_finite() {
        return x;
    }
    format!("{x:.digits$}").parse().expect("a formatted float parses")
}

/// Round to the nearest integer, ties to even.
pub fn round_int(x: f64) -> i64 {
    x.round_ties_even() as i64
}

/// Shortest text that reads back as the same float: `1.0`, `0.1`, `1e-05`, `1e+16`.
pub fn float_repr(x: f64) -> String {
    if x.is_nan() {
        return "nan".into();
    }
    if x.is_infinite() {
        return if x > 0.0 { "inf" } else { "-inf" }.into();
    }
    let s = format!("{x:?}");
    let Some((mantissa, exp)) = s.split_once('e') else { return s };
    let exp: i32 = exp.parse().expect("float exponent");
    let mantissa = mantissa.strip_suffix(".0").unwrap_or(mantissa);
    format!("{mantissa}e{}{:02}", if exp < 0 { '-' } else { '+' }, exp.abs())
}

/// A quoted string for messages: single quotes unless the text has one and no double quote.
pub fn quoted(s: &str) -> String {
    let quote = if s.contains('\'') && !s.contains('"') { '"' } else { '\'' };
    let mut out = String::with_capacity(s.len() + 2);
    out.push(quote);
    for c in s.chars() {
        match c {
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if c == quote => {
                out.push('\\');
                out.push(c);
            }
            c if (c as u32) < 0x20 || c as u32 == 0x7f => out.push_str(&format!("\\x{:02x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push(quote);
    out
}

/// `[1, 2, 3]`
pub fn int_list<T: ToString>(items: &[T]) -> String {
    format!("[{}]", items.iter().map(ToString::to_string).collect::<Vec<_>>().join(", "))
}

/// `['a', 'b']`
pub fn str_list<S: AsRef<str>>(items: &[S]) -> String {
    format!("[{}]", items.iter().map(|s| quoted(s.as_ref())).collect::<Vec<_>>().join(", "))
}

/// The first `n` characters (not bytes) of `s`.
pub fn first_chars(s: &str, n: usize) -> &str {
    s.char_indices().nth(n).map_or(s, |(i, _)| &s[..i])
}

/// The last `n` characters of `s`.
pub fn last_chars(s: &str, n: usize) -> &str {
    let len = s.chars().count();
    if len <= n { s } else { s.char_indices().nth(len - n).map_or(s, |(i, _)| &s[i..]) }
}

/// Whitespace runs collapsed to one space, ends trimmed.
pub fn squash(s: &str) -> String {
    s.split_whitespace().collect::<Vec<_>>().join(" ")
}

/// Text length in characters.
pub fn char_len(s: &str) -> usize {
    s.chars().count()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn floats_print_like_python() {
        for (x, want) in [
            (1.0, "1.0"), (0.1, "0.1"), (1e-5, "1e-05"), (1.5e-7, "1.5e-07"), (0.0001, "0.0001"), (1e16, "1e+16"),
            (1e15, "1000000000000000.0"), (-0.0, "-0.0"), (-26.0, "-26.0"), (1e100, "1e+100"),
        ] {
            assert_eq!(float_repr(x), want);
        }
    }

    #[test]
    fn rounding_is_half_even_on_the_exact_value() {
        assert_eq!(round_to(2.675, 2), 2.67); // 2.675 is just below the tie in binary
        assert_eq!(round_to(0.125, 2), 0.12);
        assert_eq!((round_int(0.5), round_int(1.5), round_int(2.5)), (0, 2, 2));
    }

    #[test]
    fn quoting() {
        assert_eq!(quoted("a"), "'a'");
        assert_eq!(quoted("it's"), "\"it's\"");
        assert_eq!(quoted("it's \"x\""), "'it\\'s \"x\"'");
        assert_eq!(str_list(&["a", "b"]), "['a', 'b']");
        assert_eq!((first_chars("héllo", 2), last_chars("héllo", 4)), ("hé", "éllo"));
    }
}
