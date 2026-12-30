//! Drives Blender. The scene library itself (`blender/*.py` at the repository root) runs inside Blender's own Python; this
//! side writes its job file, starts it and checks the frames.

pub mod anim_plan;
pub mod audit;
pub mod preview;
pub mod render;
