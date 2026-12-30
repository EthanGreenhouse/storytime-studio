//! Text normalization for TTS: spoken forms for numbers, handles and symbols; emoji stripping.
//!
//! [`to_spoken`] returns one entry per whitespace-delimited *original* word so that TTS word timings can be mapped back to
//! the untouched script words.

use std::collections::HashMap;
use std::sync::LazyLock;

use regex::Regex;

use crate::core::error::{Result, SvpError};
use crate::core::io::parse_yaml;
use crate::core::paths::repo_text;

/// Spoken-form overrides: lowercase token -> spoken text.
pub type Pronunciations = HashMap<String, String>;

const ONES: [&str; 20] = [
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen",
    "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen",
];
const TENS: [&str; 10] = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"];
const SCALES: [(u128, &str); 5] =
    [(1_000_000_000_000, "trillion"), (1_000_000_000, "billion"), (1_000_000, "million"), (1000, "thousand"), (100, "hundred")];

static EMOJI: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"[\x{1F000}-\x{1FAFF}\x{2600}-\x{27BF}\x{1F1E6}-\x{1F1FF}\x{2B00}-\x{2BFF}",
        r"\x{FE0F}\x{200D}\x{20E3}\x{2190}-\x{21FF}\x{2300}-\x{23FF}]+"
    ))
    .unwrap()
});
static NUMBER: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"^(?P<cur>[$£€])?(?P<num>[0-9][0-9,]*(?:\.[0-9]+)?)(?P<suf>[kKmMbBtT])?(?P<pct>%)?(?P<ord>st|nd|rd|th)?(?P<tail>\W*)$",
    )
    .unwrap()
});
static WORD: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"\w").unwrap());
static SPOKEN_WORD: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"[A-Za-z0-9']+").unwrap());

/// Cardinal number in English words.
pub fn int_to_words(n: u128) -> String {
    if n < 20 {
        return ONES[n as usize].into();
    }
    if n < 100 {
        let tens = TENS[(n / 10) as usize];
        return if n.is_multiple_of(10) { tens.into() } else { format!("{tens} {}", ONES[(n % 10) as usize]) };
    }
    let (value, name) = SCALES.into_iter().find(|(v, _)| n >= *v).expect("n >= 100");
    let head = format!("{} {name}", int_to_words(n / value));
    if n.is_multiple_of(value) { head } else { format!("{head} {}", int_to_words(n % value)) }
}

fn ordinal(words: &str) -> String {
    let (head, last) = words.rsplit_once(' ').map_or((String::new(), words), |(h, l)| (format!("{h} "), l));
    let last = match last {
        "one" => "first".into(),
        "two" => "second".into(),
        "three" => "third".into(),
        "five" => "fifth".into(),
        "eight" => "eighth".into(),
        "nine" => "ninth".into(),
        "twelve" => "twelfth".into(),
        _ => last.strip_suffix('y').map_or_else(|| format!("{last}th"), |stem| format!("{stem}ieth")),
    };
    head + &last
}

/// `None` for a number too long to say.
fn number_words(num: &str) -> Option<String> {
    let num = num.replace(',', "");
    let (whole, frac) = num.split_once('.').unwrap_or((&num, ""));
    let mut words = int_to_words(whole.parse().ok()?);
    if !frac.is_empty() {
        words += " point";
        for d in frac.bytes() {
            words = format!("{words} {}", ONES[usize::from(d - b'0')]);
        }
    }
    Some(words)
}

/// Load the spoken-form override map (`config/pronunciations.yaml` of the repository).
pub fn load_pronunciations() -> Result<Pronunciations> {
    let text = repo_text("config/pronunciations.yaml", include_str!("../../config/pronunciations.yaml"));
    let data = parse_yaml(&text).map_err(|e| SvpError::Permanent(format!("config/pronunciations.yaml: {e}")))?;
    let entry = |(k, v): (&String, &serde_json::Value)| {
        (k.to_lowercase(), v.as_str().map_or_else(|| v.to_string(), str::to_string))
    };
    Ok(data.as_object().into_iter().flatten().map(entry).collect())
}

/// Spoken form of one whitespace token (may contain several words, punctuation kept).
fn speak_token(token: &str, pron: &Pronunciations) -> String {
    if let Some(m) = NUMBER.captures(token)
        && let Some(mut words) = number_words(&m["num"])
    {
        if let Some(s) = m.name("suf") {
            words += match s.as_str() {
                "k" | "K" => " thousand",
                "m" | "M" => " million",
                "b" | "B" => " billion",
                _ => " trillion",
            };
        }
        if m.name("ord").is_some() {
            words = ordinal(&words);
        }
        if m.name("pct").is_some() {
            words += " percent";
        }
        if let Some(cur) = m.name("cur") {
            words += match cur.as_str() {
                "$" => " dollars",
                "£" => " pounds",
                _ => " euros",
            };
        }
        return words + &m["tail"];
    }
    let is_word = |c: char| WORD.is_match(c.encode_utf8(&mut [0; 4]));
    let core = token.trim_matches(|c| !is_word(c));
    if let Some(spoken) = pron.get(&core.to_lowercase()) {
        return token.replacen(core, spoken, 1);
    }
    // embedded replacements inside a token (e.g. "24/7", "&")
    let token = token.replace('&', " and ").replace('@', " at ").replace('+', " plus ");
    let mut out = String::with_capacity(token.len());
    let mut chars = token.chars().peekable();
    let mut prev = ' ';
    while let Some(c) = chars.next() {
        if c == '/' && prev.is_ascii_digit() && chars.peek().is_some_and(char::is_ascii_digit) {
            out += " slash ";
        } else {
            out.push(c);
        }
        prev = c;
    }
    out.trim().into()
}

/// One original script word and its spoken form.
#[derive(Debug, Clone, PartialEq)]
pub struct SpokenWord {
    /// token as written in the script, emoji removed
    pub original: String,
    /// text fed to the TTS engine (may be several words)
    pub spoken: String,
}

impl SpokenWord {
    /// Alphanumeric spoken words used for timing alignment.
    pub fn spoken_words(&self) -> Vec<&str> {
        SPOKEN_WORD.find_iter(&self.spoken).map(|m| m.as_str()).collect()
    }
}

/// Split `text` into original words with spoken forms. Emoji-only tokens are dropped.
pub fn to_spoken(text: &str, pron: &Pronunciations) -> Vec<SpokenWord> {
    let mut out: Vec<SpokenWord> = Vec::new();
    for raw in text.split_whitespace() {
        let cleaned = EMOJI.replace_all(raw, "").into_owned();
        let symbol = match cleaned.as_str() {
            "&" => Some("and"),
            "+" => Some("plus"),
            "@" => Some("at"),
            "%" => Some("percent"),
            _ => None,
        };
        if let Some(s) = symbol {
            out.push(SpokenWord { original: cleaned, spoken: s.into() });
        } else if WORD.is_match(&cleaned) {
            let spoken = speak_token(&cleaned, pron);
            out.push(SpokenWord { original: cleaned, spoken });
        } else if let Some(prev) = out.last_mut() {
            // punctuation on its own is not a word: keep it on the previous one so nothing is lost
            prev.original += &cleaned;
            prev.spoken += &cleaned;
        }
    }
    out
}

/// Join spoken forms into the string sent to the engine.
pub fn spoken_text(words: &[SpokenWord]) -> String {
    words.iter().map(|w| w.spoken.as_str()).collect::<Vec<_>>().join(" ")
}
