#!/usr/bin/env bash
set -euo pipefail

# Isolated Round 4 ASR build: based on builds/asr_tied/apxinf-unified
# (retains APXINF_ASR_TIED_EMBED + APXINF_ASR_PACKED_GEMV=lm_single).
# Adds persistent wave_dev/wave_host buffers and reuses StageSession across
# variable valid_frames instead of dropping *slot = None (bit-exact).
ROOT=/home/wwxq/apxopt/results/nx_eval_953de4
BASE_BUILD=$ROOT/builds/asr_tied
OUT=$ROOT/builds/asr_r4
SRC=$OUT/apxinf-unified
TMP_TARGET=/tmp/asr_r4_target
MODEL_MOD=$SRC/crates/apxinf-model/src/cuda_qwen3_asr/model/mod.rs

if [[ $(uname -m) != aarch64 ]]; then
  echo "Expected NX aarch64" >&2
  exit 2
fi

mkdir -p "$OUT"
if [[ ! -d "$SRC" ]]; then
  mkdir -p "$SRC"
  rsync -a --exclude=/target/ --exclude=/.git/ --exclude=/devlocal/ "$BASE_BUILD/apxinf-unified/" "$SRC/"
fi

# Apply Python exact patch (idempotent check via marker).
python3 - "$MODEL_MOD" <<'PY'
from pathlib import Path
import sys

p = Path(sys.argv[1])
src = p.read_text(encoding="utf-8")
if "wave_dev: Tensor," in src:
    print("[asr_r4] model/mod.rs already patched")
    sys.exit(0)

# 1. Imports
old = "use std::cell::RefCell;"
new = "use std::cell::{Cell, RefCell};"
assert old in src, "missing RefCell import"
src = src.replace(old, new, 1)

old = "use apxinf_core::{Device, Error, Result, Shape, Tensor};"
new = "use apxinf_core::{DType, Device, Error, Result, Shape, Tensor};"
assert old in src, "missing apxinf_core import"
src = src.replace(old, new, 1)

# 2. Struct fields
old = """    mel: RefCell<Tensor>,
    /// Frontend + audio tower + prefill session, see [`StageSession`].
    stage: RefCell<Option<StageSession>>,
}"""
new = """    mel: RefCell<Tensor>,
    /// Persistent host zero-padded 30 s waveform buffer + dirty tail watermark.
    wave_host: RefCell<Vec<f32>>,
    wave_dirty: Cell<usize>,
    /// Persistent `[SAMPLES]` F32 device waveform buffer (fixed pointer across calls).
    wave_dev: Tensor,
    /// Frontend + audio tower + prefill session, see [`StageSession`].
    stage: RefCell<Option<StageSession>>,
}"""
assert old in src, "missing struct fields anchor"
src = src.replace(old, new, 1)

# 3. Constructor init
old = """        let mel = RefCell::new(ctx.allocate_output(
            Shape::new(vec![FRAMES, MEL_BINS]),
            DTYPE,
        )?);
        Ok(Self {
            ctx: Arc::new(ctx),
            frontend,
            weights: RefCell::new(weights),
            decode_state,
            encode_ws: RefCell::new(None),
            mel,
            stage: RefCell::new(None),
        })"""
new = """        let mel = RefCell::new(ctx.allocate_output(
            Shape::new(vec![FRAMES, MEL_BINS]),
            DTYPE,
        )?);
        let wave_dev = ctx.allocate_output(Shape::new(vec![SAMPLES]), DType::F32)?;
        Ok(Self {
            ctx: Arc::new(ctx),
            frontend,
            weights: RefCell::new(weights),
            decode_state,
            encode_ws: RefCell::new(None),
            mel,
            wave_host: RefCell::new(vec![0.0f32; SAMPLES]),
            wave_dirty: Cell::new(SAMPLES),
            wave_dev,
            stage: RefCell::new(None),
        })"""
assert old in src, "missing load_with_recipe_options anchor"
src = src.replace(old, new, 1)

# 4. Persistent waveform upload
old = """        // Canonical window: zero-pad to 30 s on the host, upload once.
        let mut wave = vec![0.0f32; SAMPLES];
        wave[..samples].copy_from_slice(&waveform[..samples]);
        let host = Tensor::from_f32(vec![SAMPLES], &wave)?;
        // Stream-ordered upload: the frontend launches on the context's
        // non-blocking stream, which a legacy default-stream copy is not
        // ordered against.
        let wave_dev = apxinf_cuda_new::transfers::to_cuda_on(&self.ctx, &host)?;
        if wave_dev.device() != Device::Cuda(self.ctx.device_id()) {
            return Err(Error::Other("qwen3-asr waveform upload failed".into()));
        }"""
new = """        // Canonical window: reuse persistent 30 s host/device waveform buffers.
        // Zero only the dirty tail left by the previous longer utterance.
        {
            let mut wh = self.wave_host.borrow_mut();
            wh[..samples].copy_from_slice(&waveform[..samples]);
            let clear_end = self.wave_dirty.get().max(samples).min(SAMPLES);
            if samples < clear_end {
                wh[samples..clear_end].fill(0.0);
            }
            self.wave_dirty.set(samples);
            let host = Tensor::from_f32(vec![SAMPLES], &wh)?;
            // Stream-ordered upload into fixed device address.
            apxinf_cuda_new::transfers::copy_cpu_to_cuda_on(&self.ctx, &host, &self.wave_dev)?;
        }
        let wave_dev = &self.wave_dev;
        if wave_dev.device() != Device::Cuda(self.ctx.device_id()) {
            return Err(Error::Other("qwen3-asr waveform upload failed".into()));
        }"""
assert old in src, "missing waveform upload anchor"
src = src.replace(old, new, 1)

# 5. Fix run_stage borrow (&wave_dev -> wave_dev)
old = """        let (first_token, prompt_len) = {
            let mut slot = self.stage.borrow_mut();
            let reuse = matches!(slot.as_ref(), Some(existing) if existing.valid_frames == valid);
            if reuse {
                let session = slot
                    .as_ref()
                    .map(|existing| existing.session.clone())
                    .ok_or_else(|| Error::Other("qwen3-asr stage session disappeared".into()))?;
                session.run(|| self.run_stage(&wave_dev, valid, &suffix))?
            } else {
                *slot = None;
                let session = ExecutionSession::with_capacity(
                    STAGE_WORKSPACE_BYTES,
                    self.ctx.device_id(),
                )?;
                let prepared = session.prepare(|| self.run_stage(&wave_dev, valid, &suffix))?;
                *slot = Some(StageSession {
                    valid_frames: valid,
                    session,
                });
                prepared
            }
        };"""
new = """        let (first_token, prompt_len) = {
            let mut slot = self.stage.borrow_mut();
            match slot.as_mut() {
                Some(existing) if existing.valid_frames == valid => {
                    let session = existing.session.clone();
                    session.run(|| self.run_stage(wave_dev, valid, &suffix))?
                }
                Some(existing) => {
                    // Reuse the existing ExecutionSession so ProviderWorkspace
                    // and cached Conv2d/GEMM/Attention plans survive variable lengths.
                    let session = existing.session.clone();
                    let prepared = session.prepare(|| self.run_stage(wave_dev, valid, &suffix))?;
                    existing.valid_frames = valid;
                    prepared
                }
                None => {
                    let session = ExecutionSession::with_capacity(
                        STAGE_WORKSPACE_BYTES,
                        self.ctx.device_id(),
                    )?;
                    let prepared = session.prepare(|| self.run_stage(wave_dev, valid, &suffix))?;
                    *slot = Some(StageSession {
                        valid_frames: valid,
                        session,
                    });
                    prepared
                }
            }
        };"""
assert old in src, "missing stage session anchor"
src = src.replace(old, new, 1)

p.write_text(src, encoding="utf-8")
print("[asr_r4] patched model/mod.rs successfully")
PY

# Save reproducible unified diff
diff -u "$BASE_BUILD/apxinf-unified/crates/apxinf-model/src/cuda_qwen3_asr/model/mod.rs" "$MODEL_MOD" > "$OUT/asr_r4.patch" || true

# Seed temporary target dir from asr_tied/target for fast incremental build
rm -rf "$TMP_TARGET"
cp -a "$BASE_BUILD/target" "$TMP_TARGET"
cleanup() { rm -rf "$TMP_TARGET"; }
trap cleanup EXIT

cd "$SRC"
export PATH="$HOME/.cargo/bin:/usr/local/cuda/bin:$PATH"
export CUDA_HOME=/usr/local/cuda CUDA_PATH=/usr/local/cuda
export APXINF_CUDA_ARCH=sm_87 APXINF_CUDA_ARCH_CUTLASS=sm_87
unset APXINF_CUDNN_ROOT APXINF_CUDNN_INCLUDE_DIR APXINF_KERNEL_BUILD_ID
export LD_LIBRARY_PATH="/usr/local/cuda/targets/aarch64-linux/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export MALLOC_MMAP_THRESHOLD_=131072 MALLOC_TRIM_THRESHOLD_=131072 MALLOC_ARENA_MAX=2
export CARGO_HOME="$BASE_BUILD/cargo12"
export CARGO_TARGET_DIR="$TMP_TARGET"
export CARGO_NET_OFFLINE=true
export CARGO_BUILD_JOBS=2 APXINF_NVCC_PARALLELISM=2

echo "=== [asr_r4] cargo build start $(date -u) ==="
time cargo build --release --offline --locked -p apxinf-py --features cuda,extension-module,nx-asr-06b
SO="$TMP_TARGET/release/libapxinf_py.so"
test -s "$SO"
mkdir -p "$OUT/lib"
install -m 755 "$SO" "$OUT/lib/apxinf_py.so"
sha256sum "$OUT/lib/apxinf_py.so"
ls -lh "$OUT/lib/apxinf_py.so"
echo "=== [asr_r4] DONE $(date -u) ==="
