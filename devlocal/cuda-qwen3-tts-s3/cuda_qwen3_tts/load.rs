//! Checkpoint discovery and the loading entry point.

use std::path::Path;
use std::sync::Arc;

use apxinf_core::{Backend, Device, Error, Result};

use crate::auto::{LoadOptions, LoadedModel};

use super::model_runner::Qwen3TtsTts;

/// Registry entry for the CUDA Qwen3-TTS family.
pub fn load(
    path: &Path,
    device: Device,
    _backend: Arc<dyn Backend>,
    options: &LoadOptions,
) -> Result<LoadedModel> {
    let device_id = match device {
        Device::Cuda(device_id) => device_id,
        other => return Err(Error::UnsupportedDevice(other)),
    };
    let model = Qwen3TtsTts::load_with_autotune(path, device_id, options.autotune)?;
    Ok(LoadedModel::Tts(Box::new(model)))
}
