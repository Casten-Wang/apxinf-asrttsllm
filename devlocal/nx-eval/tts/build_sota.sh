#!/usr/bin/env bash
set -euo pipefail

# Isolated Round 4 SOTA TTS build on Orin NX (zero 4-bit quantization):
# Uses backup-and-restore trap on /home/wwxq/apxopt/src/tts/apxinf-unified
# (reusing warm Cargo target) and saves builds/tts_sota/lib/apxinf_py.so +
# builds/tts_sota/tts_sota.patch, restoring upstream source & .so bit-for-bit.
ROOT=/home/wwxq/apxopt/results/nx_eval_953de4
BASE_SRC=/home/wwxq/apxopt/src/tts/apxinf-unified
OUT=$ROOT/builds/tts_sota
BK=/tmp/tts_sota_bk_$$

if [[ $(uname -m) != aarch64 ]]; then
  echo "Expected NX aarch64" >&2
  exit 2
fi

FILES=(
  "crates/apxinf-cuda-new/native/kernels/custom/gemv.cu"
  "crates/apxinf-model/src/qwen3_tts/int8_ckpt.rs"
  "crates/apxinf-model/src/qwen3_tts/weights.rs"
  "crates/apxinf-model/src/qwen3_tts/code_predictor.rs"
  "crates/apxinf-model/src/cuda_qwen3_tts/frontend.rs"
  "crates/apxinf-model/src/cuda_qwen3_tts/model_runner/mod.rs"
)

mkdir -p "$OUT/lib" "$BK"
for f in "${FILES[@]}"; do
  mkdir -p "$BK/$(dirname "$f")"
  cp -a "$BASE_SRC/$f" "$BK/$f"
done
if [[ -f "$BASE_SRC/target/release/libapxinf_py.so" ]]; then
  mkdir -p "$BK/bin"
  cp -a "$BASE_SRC/target/release/libapxinf_py.so" "$BK/bin/libapxinf_py.so"
fi

restore() {
  for f in "${FILES[@]}"; do
    if [[ -f "$BK/$f" ]]; then
      cp -a "$BK/$f" "$BASE_SRC/$f"
    fi
  done
  if [[ -f "$BK/bin/libapxinf_py.so" ]]; then
    cp -a "$BK/bin/libapxinf_py.so" "$BASE_SRC/target/release/libapxinf_py.so"
  fi
  rm -rf "$BK"
}
trap restore EXIT

# Adapt model_runner/mod.rs's existing window_schedule() anchor on NX before calling apply_r4_tts_lab.py
python3 - "$BASE_SRC" "$ROOT/apply_r4_tts_lab.py" <<'PY'
import importlib.util
import sys
from pathlib import Path

repo = Path(sys.argv[1])
apply_path = Path(sys.argv[2])
spec = importlib.util.spec_from_file_location("apply_r4_tts_lab", apply_path)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

# Run apply_r4_tts_lab on first 5 files cleanly, then patch NX model_runner/mod.rs
# preserving window_schedule() fallback from tts_r4.patch.
src_py = apply_path.read_text(encoding="utf-8")
# Patch #6 in-memory to match NX's existing `let window_plan = window_schedule();`
mr_path = repo / "crates/apxinf-model/src/cuda_qwen3_tts/model_runner/mod.rs"
mr = mr_path.read_text(encoding="utf-8")
old_wp = "        let window_plan = window_schedule();"
if old_wp in mr:
    # Temporarily transform so apply_r4_tts_lab patches cleanly, then restore window_schedule() fallback
    mr_mod = mr.replace(old_wp, "        let mut emit_window = stream_frames().min(max_emit_window());", 1)
    # Remove duplicate later line if present — instead do exact targeted edits here for file 6!
    pass

# Apply files 1..5 using apply_r4_tts_lab source text slice
p_code = src_py[:src_py.index("# 6. model_runner/mod.rs")] + "\n"
ns = {}
exec(compile(p_code, str(apply_path), "exec"), ns)
ns["patch_repo"](repo)

# File 6: NX model_runner/mod.rs (preserves window_schedule() fallback!)
def rep(text, old, new, label):
    assert text.count(old) == 1, f"model_runner/mod.rs [{label}]: expected 1, got {text.count(old)}"
    print(f"  patched model_runner/mod.rs: {label}")
    return text.replace(old, new, 1)

mr = mr_path.read_text(encoding="utf-8")
mr = rep(mr, """fn timing_enabled() -> bool {
    std::env::var_os("APXINF_QWEN3TTS_TIMING").is_some()
}""", """/// Per-request emit-window schedule override (`APXINF_QWEN3TTS_REQ_WINDOW_SCHEDULE`).
/// Set to `"default"` or empty to force legacy doubling. When unset, falls back
/// to process-wide `window_schedule()` (preserving tts_r4 behavior).
fn effective_window_schedule() -> Vec<usize> {
    if let Ok(spec) = std::env::var("APXINF_QWEN3TTS_REQ_WINDOW_SCHEDULE") {
        let trimmed = spec.trim();
        if trimmed.is_empty() || trimmed.eq_ignore_ascii_case("default") {
            return Vec::new();
        }
        let cap = max_emit_window();
        return trimmed
            .split(',')
            .filter_map(|part| part.trim().parse::<usize>().ok())
            .filter(|frames| *frames > 0)
            .map(|frames| frames.min(cap))
            .collect();
    }
    window_schedule().to_vec()
}

/// Opt-in in-turn cross-clause acoustic continuation (`APXINF_QWEN3TTS_TURN_CONTINUE=1`,
/// default OFF). Controlled per request via `APXINF_QWEN3TTS_REQ_CONTINUE=0|1`.
fn turn_continue_enabled() -> bool {
    static ENABLED: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *ENABLED.get_or_init(|| {
        std::env::var("APXINF_QWEN3TTS_TURN_CONTINUE")
            .map(|v| {
                let t = v.trim().to_ascii_lowercase();
                !matches!(t.as_str(), "" | "0" | "false" | "off" | "no")
            })
            .unwrap_or(false)
    })
}

fn req_continue_enabled() -> bool {
    std::env::var("APXINF_QWEN3TTS_REQ_CONTINUE")
        .map(|v| {
            let t = v.trim().to_ascii_lowercase();
            !matches!(t.as_str(), "" | "0" | "false" | "off" | "no")
        })
        .unwrap_or(false)
}

const MAX_CONT_PREFILL_ROWS: usize = 176;

fn timing_enabled() -> bool {
    std::env::var_os("APXINF_QWEN3TTS_TIMING").is_some()
}""", "env helpers")

mr = rep(mr, """pub struct Qwen3TtsTts {
    model: Qwen3TtsModel,
    decoder: Code2WavDecoder,
    frontend: Frontend,
    config: Config,
}

impl Qwen3TtsTts {
    pub fn load_with_autotune(directory: &Path, device_id: usize, autotune: bool) -> Result<Self> {
        let config = Config::load(directory)?;
        let model = Qwen3TtsModel::load(directory, device_id, autotune)?;
        let decoder = Code2WavDecoder::load(directory, device_id, autotune)?;
        let frontend = Frontend::load(directory)?;
        eprintln!(
            "[qwen3-tts] voice pack: {} (fixed_zh, 67 reference frames)",
            frontend.voice_pack().display()
        );
        Ok(Self {
            model,
            decoder,
            frontend,
            config,
        })
    }""", """pub struct Qwen3TtsTts {
    model: Qwen3TtsModel,
    decoder: Code2WavDecoder,
    frontend: Frontend,
    config: Config,
    turn_anchor: Option<(Vec<i32>, Vec<f32>)>,
}

impl Qwen3TtsTts {
    pub fn load_with_autotune(directory: &Path, device_id: usize, autotune: bool) -> Result<Self> {
        let config = Config::load(directory)?;
        let model = Qwen3TtsModel::load(directory, device_id, autotune)?;
        let decoder = Code2WavDecoder::load(directory, device_id, autotune)?;
        let frontend = Frontend::load(directory)?;
        eprintln!(
            "[qwen3-tts] voice pack: {} ({} reference frames, {} ref_ids)",
            frontend.voice_pack().display(),
            frontend.ref_codec_rows(),
            frontend.ref_ids_len()
        );
        Ok(Self {
            model,
            decoder,
            frontend,
            config,
            turn_anchor: None,
        })
    }""", "struct turn_anchor + log")

mr = rep(mr, """        let ids = self.frontend.prompt_ids(&body);
        let (text_len, projected) = self.model.project_text_tokens(&ids)?;
        let (prompt_rows, matrix) = self.frontend.prefill_matrix(&projected, text_len);""", """        let cont_on = turn_continue_enabled();
        let req_cont = cont_on && req_continue_enabled();
        let use_cont = if cont_on && !req_cont {
            self.turn_anchor = None;
            None
        } else if req_cont {
            self.turn_anchor.as_ref().and_then(|(cb, cc)| {
                let hidden = crate::qwen3_tts::config::TXT_HIDDEN;
                let fixed = self.frontend.prefix_rows()
                    + self.frontend.ref_ids_len()
                    + cb.len()
                    + body.len()
                    + 2
                    + self.frontend.ref_codec_rows();
                let avail = MAX_CONT_PREFILL_ROWS.saturating_sub(fixed);
                let avail_frames = avail.min(cc.len() / hidden);
                if avail_frames >= 4 {
                    Some((cb.as_slice(), &cc[..avail_frames * hidden]))
                } else {
                    None
                }
            })
        } else {
            None
        };
        let (ids, cont_codec): (Vec<i32>, &[f32]) = match use_cont {
            Some((cb, cc)) => (self.frontend.prompt_ids_with_cont(&body, cb), cc),
            None => (self.frontend.prompt_ids(&body), &[]),
        };
        let (text_len, projected) = self.model.project_text_tokens(&ids)?;
        let (prompt_rows, matrix) =
            self.frontend
                .prefill_matrix_with_cont(&projected, text_len, cont_codec);""", "continuation prefill")

mr = rep(mr, "        let window_plan = window_schedule();", """        let window_plan = effective_window_schedule();
        let mut anchor_codec: Vec<f32> = Vec::new();
        let record_anchor = cont_on && !req_cont;""", "window_plan override + record_anchor")

mr = rep(mr, """            let t_embed = Instant::now();
            let mut sum = self.model.frame_embedding_sum(&frame)?;
            for (value, pad) in sum.iter_mut().zip(pad.iter()) {
                *value += pad;
            }""", """            let t_embed = Instant::now();
            let mut sum = self.model.frame_embedding_sum(&frame)?;
            if record_anchor {
                anchor_codec.extend_from_slice(&sum);
            }
            for (value, pad) in sum.iter_mut().zip(pad.iter()) {
                *value += pad;
            }""", "record anchor codec")

mr = rep(mr, """        if frames == 0 {
            return Err(Error::Other("Qwen3-TTS produced no codec frames".into()));
        }""", """        if frames == 0 {
            return Err(Error::Other("Qwen3-TTS produced no codec frames".into()));
        }
        if record_anchor && frames >= 4 && !anchor_codec.is_empty() {
            self.turn_anchor = Some((body.clone(), anchor_codec));
        }""", "commit turn_anchor")

mr_path.write_text(mr, encoding="utf-8")
print("[tts_sota] all 6 files patched cleanly")
PY

: > "$OUT/tts_sota.patch"
for f in "${FILES[@]}"; do
  diff -u --label "a/$f" --label "b/$f" "$BK/$f" "$BASE_SRC/$f" >> "$OUT/tts_sota.patch" || true
done
wc -l "$OUT/tts_sota.patch"

cd "$BASE_SRC"
export PATH="$HOME/.cargo/bin:/usr/local/cuda/bin:$PATH"
export CUDA_HOME=/usr/local/cuda CUDA_PATH=/usr/local/cuda
export APXINF_CUDA_ARCH=sm_87 APXINF_CUDA_ARCH_CUTLASS=sm_87
unset APXINF_CUDNN_ROOT APXINF_CUDNN_INCLUDE_DIR
export LD_LIBRARY_PATH="/usr/local/cuda/targets/aarch64-linux/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export MALLOC_MMAP_THRESHOLD_=131072 MALLOC_TRIM_THRESHOLD_=131072 MALLOC_ARENA_MAX=2
export CARGO_NET_OFFLINE=true
export CARGO_BUILD_JOBS=2 APXINF_NVCC_PARALLELISM=2

echo "=== [tts_sota] incremental cargo build start $(date -u) ==="
time cargo build --release --offline -p apxinf-py --features cuda,extension-module
SO="$BASE_SRC/target/release/libapxinf_py.so"
test -s "$SO"
install -m 755 "$SO" "$OUT/lib/apxinf_py.so"
sha256sum "$OUT/lib/apxinf_py.so"
ls -lh "$OUT/lib/apxinf_py.so"
echo "=== [tts_sota] DONE $(date -u) ==="
