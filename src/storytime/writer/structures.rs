//! Episode structures: the shapes a script can take, so episodes vary instead of all being one week.
//!
//! The owner's reference video is a style reference only (the look). These shapes come from patterns used by successful
//! short-form channels (sources and caveats: docs/research.md). Every episode keeps the series' core: a hook readable on
//! mute, causal escalation, a twist and a one-line kicker. The structure decides how the middle is cut up and labelled.
//!
//! `svp brief` gives each episode one structure: the premise's `Shape:` line when it names one, otherwise the one used
//! least recently ([`choose`]; `week` comes last in the order, so it stays occasional). The draft echoes the name in
//! `structure` and the checks apply its header rule.

#[derive(Debug, PartialEq)]
pub struct Structure {
    pub name: &'static str,
    /// a few words for menus
    pub label: &'static str,
    /// how the episode is cut up (for the writer)
    pub shape: &'static str,
    /// a beat outline the writer can follow
    pub beats: &'static str,
    /// distinct chapter headers required (0 = headers optional)
    pub min_chapters: usize,
}

/// Episodes made before structures existed have no structure field; they were all weeks.
pub const LEGACY: &str = "week";

pub const STRUCTURES: &[Structure] = &[
    Structure {
        name: "escalation",
        label: "cold open, nonstop escalation",
        shape: "Start on the strange thing already happening (the first shot shows the rule in action, not someone explaining it), then every beat is caused by the one before (but... so... therefore...), each bigger, until it lands on you. No chapter headers: the speed is the point.",
        beats: "line 0: the rule, while the first shot already shows it -> reaction -> consequence 1 -> so 2 -> so 3 (campus-wide) -> 4 (impossible) -> it turns on you (the twist) -> kicker",
        min_chapters: 0,
    },
    Structure {
        name: "promise",
        label: "promise the ending up front",
        shape: "Line 0 is the setup; within the first two or three lines the narrator promises where this ends up ('By Friday, you owe him 390 hours.'), so the viewer stays to see how. Then causal beats that get there, and an ending that pays the promise with one extra turn nobody saw coming. Headers optional.",
        beats: "setup -> the promise of the end state -> how it started -> but... -> so... -> the promised moment -> one turn past it (the twist) -> kicker",
        min_chapters: 0,
    },
    Structure {
        name: "flash_forward",
        label: "flash forward, then rewind",
        shape: "Open on the most absurd image of the episode for one or two lines (instantly readable: Brody being sworn in as dean, the dorm on fire, 400 people chanting your name), then rewind with a header like 3 DAYS EARLIER and show how it got there. The ending catches up with the opening image and goes one step further.",
        beats: "the absurd end image + one flat line -> 3 DAYS EARLIER: the normal start -> 2-3 escalating beats -> NOW: back at the opening image -> one step past it (the twist) -> kicker",
        min_chapters: 2,
    },
    Structure {
        name: "one_night",
        label: "one night against the clock",
        shape: "The whole story happens in one night or one morning. Chapter headers are clock times and the clock is the stakes: the exam, deadline or alarm gets closer while things get worse. A timer or elapsed overlay helps.",
        beats: "setup with the deadline -> 11 PM -> 1 AM -> 3 AM (impossible) -> 6 AM -> 8 AM (the deadline: the twist) -> kicker",
        min_chapters: 3,
    },
    Structure {
        name: "types",
        label: "types of people under the rule",
        shape: "A quick list of how different kinds of students deal with the rule (or the same situation): each type is one chapter of one or two shots, its header names the type, and each is funnier than the last. The last type is you, and it turns the list on you.",
        beats: "setup: the rule -> THE EXPLOITER (Brody) -> THE PANICKER -> THE GENIUS -> THE ONE WHO MISSED IT -> YOU (the twist) -> kicker",
        min_chapters: 3,
    },
    Structure {
        name: "negotiation",
        label: "one conversation that spirals",
        shape: "Almost all dialogue: one scene, one conversation (you and Brody, you and the RA, or Brody and an official), in which every reply raises the stakes. The narrator only sets it up and lands the kicker. Cut between closeups of the speakers and vary the camera; overlays (card, stamp, text_message) carry the numbers. No headers.",
        beats: "narrator setup -> Brody's opening demand -> your counter -> his escalation -> an official steps in -> the deal nobody should sign -> the twist -> narrator kicker",
        min_chapters: 0,
    },
    Structure {
        name: "week",
        label: "days of the week",
        shape: "A day-by-day escalation: one concrete visual gag per day, each day bigger or weirder than the last, then a result chapter. Use it now and then, not by default.",
        beats: "setup + reaction -> MONDAY (normal-ish) -> TUESDAY -> WEDNESDAY (impossible) -> THURSDAY -> FRIDAY (most extreme image) -> result chapter with the twist -> kicker",
        min_chapters: 3,
    },
];

pub fn normalize(name: &str) -> String {
    name.trim().to_lowercase().replace('-', " ").split_whitespace().collect::<Vec<_>>().join("_")
}

pub fn get(name: &str) -> Option<&'static Structure> {
    let name = normalize(name);
    STRUCTURES.iter().find(|s| s.name == name)
}

/// The names, in rotation order.
pub fn names() -> Vec<&'static str> {
    STRUCTURES.iter().map(|s| s.name).collect()
}

/// The premise's own structure when it names a known one, else the one used least recently.
///
/// `recent` is newest first; a structure never used wins over any used one, ties go by the order of [`STRUCTURES`].
pub fn choose(recent: &[String], preferred: &str) -> &'static Structure {
    if let Some(s) = get(preferred) {
        return s;
    }
    let seen: Vec<String> = recent.iter().map(|r| normalize(r)).collect();
    let age = |s: &Structure| seen.iter().position(|r| r == s.name).unwrap_or(seen.len() + 1);
    STRUCTURES.iter().rev().max_by_key(|s| age(s)).expect("there are structures") // the last maximum = first in order
}

/// One line per structure, for the premise brief.
pub fn menu() -> String {
    STRUCTURES.iter().map(|s| format!("- {}: {}. {}", s.name, s.label, s.shape)).collect::<Vec<_>>().join("\n")
}
