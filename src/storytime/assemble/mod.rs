//! Voice + video assembly: [`voice`] -> voice.wav/voice.json; [`timeline`] -> story_spec.json; [`render`] -> final.mp4 +
//! thumb.jpg through the Remotion `StoryShort` composition. [`sfx_gen`] and [`music_gen`] make the sounds.

pub mod music_gen;
pub mod nprandom;
pub mod render;
pub mod sfx_gen;
pub mod timeline;
pub mod voice;
#[allow(clippy::excessive_precision)]
mod ziggurat;
