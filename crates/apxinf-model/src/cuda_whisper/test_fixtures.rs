//! One fixtures root for every parity test in this family.
//!
//! `APXINF_WHISPER_FIXTURES` names the directory that holds the reference
//! artifacts. A single value must serve all five `#[ignore]`d oracle tests, so
//! the value is either
//!
//! - the **fixtures root** that contains the per-stage subdirectories
//!   (`frontend/`, `encoder/`, `decoder/`), or
//! - one of those subdirectories directly (legacy layout, still accepted when
//!   the directory is named after the stage it holds).
//!
//! Every test resolves its artifacts through [`fixture_dir`], so `cargo test --
//! --ignored` is runnable from one `APXINF_WHISPER_FIXTURES` value instead of
//! requiring a different root per test module.

use std::path::{Path, PathBuf};

/// Stage subdirectories under the fixtures root.
pub(crate) const FRONTEND: &str = "frontend";
pub(crate) const ENCODER: &str = "encoder";
pub(crate) const DECODER: &str = "decoder";

/// The configured `APXINF_WHISPER_FIXTURES` value, verbatim.
pub(crate) fn fixtures_root() -> PathBuf {
    PathBuf::from(
        std::env::var("APXINF_WHISPER_FIXTURES")
            .unwrap_or_else(|_| panic!("APXINF_WHISPER_FIXTURES must point at the reference fixtures")),
    )
}

/// Directory holding the artifacts for one stage (`frontend`, `encoder`,
/// `decoder`).
///
/// Accepts both layouts: `<root>/<stage>/` when the root holds the per-stage
/// subdirectories, or `<root>` itself when the value already names that stage's
/// directory.
pub(crate) fn fixture_dir(stage: &str) -> PathBuf {
    let root = fixtures_root();
    resolve(&root, stage)
}

fn resolve(root: &Path, stage: &str) -> PathBuf {
    let nested = root.join(stage);
    if nested.is_dir() {
        return nested;
    }
    if root.file_name().and_then(|name| name.to_str()) == Some(stage) {
        return root.to_path_buf();
    }
    // Neither shape matched: return the nested path so the caller's error names
    // the directory the test actually wanted.
    nested
}

/// The checkpoint directory (`APXINF_WHISPER_CHECKPOINT`).
pub(crate) fn checkpoint_dir() -> PathBuf {
    PathBuf::from(
        std::env::var("APXINF_WHISPER_CHECKPOINT")
            .unwrap_or_else(|_| panic!("APXINF_WHISPER_CHECKPOINT must point at the converted checkpoint")),
    )
}

#[cfg(test)]
mod tests {
    use super::resolve;
    use std::path::Path;

    #[test]
    fn resolves_nested_stage_directories() {
        let root = Path::new("/fixtures");
        assert_eq!(resolve(root, "decoder"), root.join("decoder"));
    }

    #[test]
    fn accepts_a_root_that_already_names_the_stage() {
        // Nothing exists on disk here, so the filename check decides: a value
        // that already ends in the stage name stays as-is rather than gaining a
        // second copy of it.
        let root = Path::new("/fixtures/decoder");
        assert_eq!(resolve(root, "decoder"), root.to_path_buf());
    }

    #[test]
    fn an_unrelated_root_still_reports_the_nested_path() {
        let root = Path::new("/elsewhere");
        assert_eq!(resolve(root, "frontend"), root.join("frontend"));
    }
}
