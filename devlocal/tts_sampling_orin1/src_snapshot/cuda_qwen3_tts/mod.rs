//! CUDA Qwen3-TTS-12Hz-1.7B-Base text-to-speech family.

pub mod config;
pub mod frontend;
pub mod load;
mod model_runner;

pub use model_runner::Qwen3TtsTts;
