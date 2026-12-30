//! Storytime: original animated comedy shorts with a free AI voice and blocky 3D scenes.
//!
//! [`catalog`] is the closed vocabulary (sets, poses, props, cameras, voices, ...), [`models`] the files of an episode,
//! [`stages`] the pipeline steps and [`studio`] what `svp make` runs.

pub mod assemble;
pub mod blender;
pub mod catalog;
pub mod models;
pub mod package;
pub mod premises;
pub mod qa;
pub mod stages;
pub mod studio;
pub mod writer;
