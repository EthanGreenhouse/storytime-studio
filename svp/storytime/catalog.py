"""The closed vocabulary every storytime component shares.

The writer may only use these names in a shot list; the Blender library must render every one of them; validation
rejects anything else. Adding a name means: add it here, then teach the Blender library to render it (a test checks
that the library covers the whole catalog).

Style target (D26, owner's reference format): MINIMAL round-head 3D cartoon. Big sphere heads (about shoulder width),
solid black oval eyes with no whites, short dark brow strokes, a simple mouth (line / smile / small O), no nose or a
tiny one; rounded capsule torso, short arms with round mitten hands, short rounded legs, plain shoes. Matte solid
colours, no textures, no logos except a character's signature mark. Sets (2026-12-28 look) are warm walls with a few
signature shapes (window and curtains, framed art, lamp, plant) and enough furniture to feel lived in; soft, warm, even
lighting with gentle ambient occlusion, everything in sharp focus; cameras mostly straight-on at
eye level with frequent face closeups; 30 fps motion. Characters
talk (mouth shapes) and blink. Vertical 1080x1920. Characters and sets are our own designs.
"""

from __future__ import annotations

# Places. A college comedy series: campus life, frat, engineering.
SETS: dict[str, str] = {
    "dorm_room": "small two-bed dorm room, posters, mini fridge, messy desk",
    "frat_living_room": "frat house living room, worn couch, flags, red cups everywhere",
    "frat_party": "packed frat party at night, coloured lights, beer pong table, crowd",
    "frat_basement": "dim frat basement, string lights, old couch, pool table",
    "lecture_hall": "big tiered lecture hall, projector screen, rows of seats",
    "classroom": "small classroom, whiteboard, a few desks",
    "engineering_lab": "engineering lab, workbenches, robot parts, oscilloscope, whiteboard full of equations",
    "library": "quiet library, tall shelves, study tables, green lamps",
    "dining_hall": "campus dining hall, trays, long tables, food counter",
    "campus_quad": "campus quad by day, grass, paths, brick buildings, a clock tower",
    "parking_lot": "campus parking lot, a few cars, a parking enforcement cart",
    "gym": "campus gym, weights, mirrors, treadmills",
    "professor_office": "cluttered professor's office, bookshelves, desk, diploma on the wall",
    "apartment_kitchen": "small off-campus apartment kitchen, dishes piled up",
    "bathroom": "dorm bathroom, sinks, mirror, shower stalls",
    "convenience_store": "late-night convenience store, snack aisles, counter, slushie machine",
    "campus_police": "campus police office, desk, holding bench, notice board",
    "stadium": "college football stadium, bleachers, field, scoreboard",
    "graduation_stage": "graduation stage outdoors, podium, banners, rows of chairs",
    "street_night": "college town street at night, bars, neon signs",
}

POSES: dict[str, str] = {
    "stand": "standing relaxed",
    "walk": "mid-stride walking",
    "run": "running, arms pumping",
    "sit": "sitting (on a chair, couch or bench if the set has one, else the floor)",
    "point": "pointing forward with one arm",
    "arms_up": "both arms raised (celebrating or panicking)",
    "arms_crossed": "arms crossed",
    "facepalm": "one hand on the face",
    "shrug": "shoulders up, palms out",
    "hands_on_hips": "hands on hips",
    "phone": "looking at a phone held in one hand",
    "typing": "typing on a laptop",
    "drink": "drinking from a cup or can",
    "hold": "holding the shot's prop in front of them with both hands",
    "sleep": "asleep (head down on a desk, or lying down)",
    "fall": "falling over backwards",
    "kneel": "on one knee",
    "cower": "crouched, arms over head",
    "flex": "flexing both arms",
    "wave": "waving",
}

# Poses the writer no longer gets (still drawable for old episodes). A draft that uses one gets the replacement.
# arms_crossed: the arms sink into the torso and read as a glitch (owner, 2026-12-29).
# sleep: head down on a desk behind a giant pillow; the camera crops in and hides the rest of the shot (owner
# 2026-12-30, after it spoiled three cold opens). Asleep = hold a pillow, sleepy, emote zzz.
RETIRED_POSES: dict[str, str] = {"arms_crossed": "hands_on_hips", "sleep": "hold"}
RETIRED_POSE_PROPS: dict[str, str] = {"sleep": "pillow"}   # the prop the replacement needs, when none was given

EXPRESSIONS: dict[str, str] = {
    "neutral": "dot eyes, flat mouth",
    "happy": "smile, raised brows",
    "smug": "half-lidded eyes, lopsided smirk",
    "shocked": "wide eyes, open round mouth",
    "angry": "slanted brows, frown",
    "sad": "drooping brows, small frown",
    "crying": "tears streaming, wobbly mouth",
    "scared": "wide eyes, raised brows, gritted teeth",
    "confused": "one brow up, mouth to one side",
    "love": "heart eyes, big smile",
    "sleepy": "half-closed eyes, small mouth",
    "determined": "low brows, firm mouth",
    "laughing": "eyes closed in arcs, big open mouth",
    "sweating": "nervous smile, sweat drop",
}

PROPS: dict[str, str] = {
    "phone": "smartphone",
    "laptop": "open laptop",
    "red_cup": "red party cup",
    "textbook": "thick textbook",
    "backpack": "backpack",
    "pizza_box": "pizza box",
    "energy_drink": "energy drink can",
    "calculator": "graphing calculator",
    "graded_paper": "exam paper with a big red grade",
    "money_stack": "stack of cash",
    "trophy": "gold trophy",
    "controller": "game controller",
    "keg": "beer keg",
    "robot": "small homemade robot",
    "drone": "small quadcopter drone",
    "soldering_iron": "soldering iron",
    "coffee": "coffee cup",
    "ramen": "cup of instant ramen",
    "football": "american football",
    "megaphone": "megaphone",
    "parking_ticket": "parking ticket",
    "diploma": "rolled diploma with a ribbon",
    "id_card": "student ID card",
    "car_keys": "car keys",
    "frat_paddle": "wooden frat paddle with greek letters",
    "whiteboard_marker": "whiteboard marker",
    "duffel_bag": "duffel bag",
    "pillow": "pillow",
}

CAMERAS: dict[str, str] = {
    "wide": "whole set visible, all characters full body",
    "medium": "characters from the waist up",
    "closeup": "one character's head and shoulders fill the frame",
    "extreme_closeup": "one character's face fills the frame (reaction beat)",
    "low_angle": "camera low looking up (power, menace)",
    "top_down": "straight down from above",
    "over_shoulder": "behind one character looking at another",
    "prop_closeup": "the shot's main prop fills the frame",
}

POSITIONS = ("left", "center", "right", "background")

# 2D overlays the assembly step draws on top of a shot (not rendered in Blender).
OVERLAY_KINDS: dict[str, str] = {
    "none": "nothing",
    "card": "white rounded card with a short label + big value (e.g. 'GPA' / '1.2', 'BALANCE' / '$11.00')",
    "timer": "big countdown clock showing the value (e.g. '0:28')",
    "text_message": "phone text bubble with the value as the message, label = sender",
    "stamp": "big angled stamp across the frame (value, e.g. 'REJECTED', 'EXPELLED')",
    "counter": "label + number ticking up or down to the value (e.g. 'FOLLOWERS' -> '1,204')",
    "phone_call": "full-screen incoming-call screen: label = caller (e.g. 'Mom', 'Dean's Office'), value = subline "
                  "(e.g. 'incoming call...'), red and green buttons",
    "elapsed": "small time readout near the bottom that ticks up to the value (e.g. '40 min'); for waiting gags",
}

# Shot.header: a big yellow chapter title at the top of the frame (e.g. 'MONDAY', 'FINALS WEEK', 'DAY 3') that stays
# on screen across consecutive shots with the same header. Max 18 characters, upper case on screen.
HEADER_MAX = 18
TAG_MAX = 12   # characters in a head tag (ShotCharacter.tag)

# Talking/blinking frame variants the scene renderer produces per shot (SceneManifest.ShotFrames.variants).
# "<char_id>:half" / "<char_id>:open" = that character's mouth half/fully open (everything else as the base frame);
# "blink" = every character's eyes closed, mouths as the base frame.
MOUTH_STATES = ("half", "open")

# Camera / edit effects the assembly step applies to a shot.
EFFECTS: dict[str, str] = {
    "none": "static cut (default; the reference format barely moves the camera)",
    "zoom_in": "fast punch-in",
    "zoom_out": "pull back to reveal",
    "shake": "screen shake",
    "flash": "white flash at the start",
    "slow_mo": "slow push-in held longer",
    "whip": "whip-pan transition into this shot",
}

# motion (owner, second reference: "small animations in frames ... hearts move, panning in with small head tilts").
# Little 2D sprites the assembly step floats around a character's head (anchored to the head, loop while the shot runs).
EMOTES: dict[str, str] = {
    "none": "nothing (default; use emotes on about a third of shots, where they sell the feeling)",
    "hearts": "small pink hearts rising and fading beside the head (crush, smitten, adoring)",
    "blah": "'blah blah' speech bubbles popping in and out above the head (someone talking on and on, not listened to)",
    "sparkles": "white four-point sparkles twinkling around the head (smug, proud, fancy, clean)",
    "zzz": "'z z z' drifting up (asleep, bored to sleep)",
    "tears": "blue tear streams under the eyes (crying)",
    "sweat": "a sweat drop sliding down the side of the head (nervous, caught, awkward)",
    "anger": "red anger mark pulsing at the temple (annoyed, furious)",
    "question": "a '?' bobbing above the head (confused)",
    "exclaim": "a '!' popping above the head (surprise, sudden realisation)",
    "steam": "white puffs from the head (fuming, exhausted sigh)",
    "music": "music notes drifting up (happy, humming, vibing)",
    "money": "green dollar signs floating up (rich, paid, greedy)",
}

# how a character moves during its shot (Blender keys it; rendered as a short animation).
# Every character breathes and sways a little and speakers bob their head while talking, whatever is chosen here.
MOTIONS: dict[str, str] = {
    "idle": "default: breathing, slow sway, a small head tilt now and then",
    "nod": "nods yes",
    "shake_head": "shakes head no",
    "tilt": "head tilted to one side, held (curious, judging, 'really?')",
    "bounce": "bouncy excited bobbing",
    "slump": "sinks down, head drops (defeated, sad)",
    "tremble": "small fast shiver (scared, cold, nervous)",
    "look_around": "turns head left and right (searching, suspicious)",
    "lean_in": "leans toward the camera / the other character (intrigued, intimidating)",
    "gesture": "arm gesture while talking (explaining, ranting)",
}

# slow camera movement over the whole shot, applied by the assembly step (smooth, ~4-8% over the shot).
# "auto" = the assembler picks a subtle push-in or drift for variety (the reference moves the camera on most shots).
CAMERA_MOVES: dict[str, str] = {
    "auto": "default: a subtle push-in or drift chosen by the assembler",
    "none": "locked off (use for phone screens, overlays, and fast back-and-forth cuts)",
    "push_in": "slow push in toward the focus (tension, realisation)",
    "pull_out": "slow pull back (reveal, aftermath)",
    "pan_left": "slow drift to the left",
    "pan_right": "slow drift to the right",
    "drift_up": "slow tilt up (awe, looming)",
}

SFX = ("none", "whoosh", "boing", "record_scratch", "ding", "crowd_gasp", "crowd_cheer", "laugh_track",
       "punch", "glass_break", "siren", "cash_register", "fart", "heartbeat", "dramatic_sting", "phone_buzz")

# Free Kokoro voices (svp.audio.tts). The narrator voice is set per series; characters get their own.
VOICES: dict[str, str] = {
    "am_michael": "US male, warm, mid",
    "am_adam": "US male, deep",
    "am_puck": "US male, playful",
    "am_fenrir": "US male, rough",
    "am_eric": "US male, bright",
    "am_liam": "US male, young",
    "am_onyx": "US male, low",
    "af_heart": "US female, warm",
    "af_bella": "US female, bright",
    "af_nicole": "US female, soft",
    "af_sarah": "US female, mature",
    "af_sky": "US female, young",
    "bm_george": "UK male, posh",
    "bm_lewis": "UK male, mid",
    "bf_emma": "UK female",
}

# Parametric character looks (svp.storytime.models.CharacterLook). The Blender library builds any combination.
SKIN_TONES = ("very_light", "light", "medium_light", "medium", "medium_dark", "dark", "very_dark")
HAIR_STYLES = ("bald", "buzz", "short", "swoop", "curly", "afro", "long", "ponytail", "bun", "mullet", "spiky",
               "middle_part", "side_part")
HAIR_COLORS = ("black", "dark_brown", "brown", "blonde", "red", "gray", "white", "blue", "pink")
TOPS = ("tshirt", "hoodie", "polo", "button_up", "tank_top", "jersey", "lab_coat", "suit_jacket", "sweater", "vest")
BOTTOMS = ("jeans", "shorts", "khakis", "sweatpants", "skirt", "suit_pants")
ACCESSORIES = ("none", "glasses", "sunglasses", "backwards_cap", "beanie", "headphones", "chain", "lanyard",
               "safety_goggles", "visor", "bandana")
BUILDS = ("slim", "average", "big", "buff")
COLORS = ("red", "orange", "yellow", "green", "teal", "blue", "navy", "purple", "pink", "white", "gray", "black",
          "brown", "beige", "maroon", "pastel_blue", "pastel_pink", "neon_green")
