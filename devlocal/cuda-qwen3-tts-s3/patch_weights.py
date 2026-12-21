#!/usr/bin/env python3
"""Add the text-side `text_projection` MLP and a host-weight accessor to the
CUDA Qwen3-TTS weight store. Fails loudly if any anchor drifted."""
import io
import sys

PATH = "crates/apxinf-model/src/qwen3_tts/weights.rs"

with io.open(PATH, encoding="utf-8") as handle:
    src = handle.read()


def replace(old, new, note):
    global src
    count = src.count(old)
    if count != 1:
        sys.exit("anchor %r matched %d times (%s)" % (old[:60], count, note))
    src = src.replace(old, new)
    print("patched:", note)


replace(
    "const EXPECTED_CONSUMED_KEYS: usize = TXT_LAYERS * 11 + 4 + PRED_LAYERS * 11 + 3 + 2 * PRED_GROUPS;",
    "const EXPECTED_CONSUMED_KEYS: usize =\n"
    "    TXT_LAYERS * 11 + 8 + PRED_LAYERS * 11 + 3 + 2 * PRED_GROUPS;",
    "expected consumed keys +4 (text_projection)",
)

replace(
    "const BASE_LOADED_BYTES: usize = 3_816_567_296;",
    "const BASE_LOADED_BYTES: usize = 3_816_567_296;\n"
    "/// `talker.text_projection`: two biased `[TXT_HIDDEN, TXT_HIDDEN]` linears\n"
    "/// (`linear_fc1.weight` + `linear_fc1.bias` + `linear_fc2.weight` +\n"
    "/// `linear_fc2.bias`), bf16 — read by the serving front end only.\n"
    "const TEXTPROJ_BYTES: usize = 2 * TXT_HIDDEN * TXT_HIDDEN * 2 + 2 * TXT_HIDDEN * 2;",
    "text_projection byte constant",
)

replace(
    "    BASE_LOADED_BYTES\n        + if switches.qkv_pack {",
    "    BASE_LOADED_BYTES\n        + TEXTPROJ_BYTES\n        + if switches.qkv_pack {",
    "expected bytes includes text_projection",
)

replace(
    "    TXT_LAYERS * (10 + switches.qkv_pack as usize)\n        + 4\n",
    "    TXT_LAYERS * (10 + switches.qkv_pack as usize)\n        + 8\n",
    "expected tensors +4 (text_projection)",
)

# The 4 text_projection tensors, loaded right after the non-layer block.
replace(
    "        consumed_keys += 4;\n\n        // Code predictor:",
    """        consumed_keys += 4;

        // Text-side front end (`talker.text_projection`): the 2-layer SiLU MLP
        // that maps text-token embeddings into talker width. Only the serving
        // front end reads these; the decode graph never touches them.
        let fc1_w = transpose(
            &tensors,
            "talker.text_projection.linear_fc1.weight",
            TXT_HIDDEN,
            TXT_HIDDEN,
        )?;
        let fc1_b = direct(
            &tensors,
            "talker.text_projection.linear_fc1.bias",
            &[TXT_HIDDEN],
        )?;
        let fc2_w = transpose(
            &tensors,
            "talker.text_projection.linear_fc2.weight",
            TXT_HIDDEN,
            TXT_HIDDEN,
        )?;
        let fc2_b = direct(
            &tensors,
            "talker.text_projection.linear_fc2.bias",
            &[TXT_HIDDEN],
        )?;
        for (key, tensor) in [
            ("textproj.fc1.w".to_owned(), fc1_w),
            ("textproj.fc1.b".to_owned(), fc1_b),
            ("textproj.fc2.w".to_owned(), fc2_w),
            ("textproj.fc2.b".to_owned(), fc2_b),
        ] {
            if tensor.dtype() != DTYPE {
                return Err(Error::Other(format!(
                    "weight {key} has dtype {}, expected {DTYPE}",
                    tensor.dtype()
                )));
            }
            total_bytes += tensor.size_in_bytes();
            loaded_keys += 1;
            host.insert(key, tensor);
        }
        consumed_keys += 4;

        // Code predictor:""",
    "load talker.text_projection",
)

# Host accessor next to `get`.
replace(
    "    pub fn get(&mut self, ctx: &Context, key: &str) -> Result<Tensor> {",
    """    /// Host copy of a loaded tensor — the lazy-upload source. Serving-side
    /// embedding assembly reads the codebook tables here, so a per-frame code
    /// sum costs no device round trip.
    pub fn host(&self, key: &str) -> Result<&Tensor> {
        self.host
            .get(key)
            .ok_or_else(|| Error::Other(format!("host weight {key} missing")))
    }

    pub fn get(&mut self, ctx: &Context, key: &str) -> Result<Tensor> {""",
    "host weight accessor",
)

with io.open(PATH, "w", encoding="utf-8") as handle:
    handle.write(src)
print("wrote", PATH)
