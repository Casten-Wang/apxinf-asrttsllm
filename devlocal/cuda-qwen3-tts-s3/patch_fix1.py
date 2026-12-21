import io, sys

CARGO = "crates/apxinf-model/Cargo.toml"
RUNNER = "crates/apxinf-model/src/cuda_qwen3_tts/model_runner/mod.rs"

s = io.open(CARGO, encoding="utf-8").read()
old = 'cuda = ["dep:apxinf-cuda-new"]'
new = 'cuda = ["dep:apxinf-cuda-new", "dep:apxinf-tokenizer"]'
if s.count(old) != 1:
    sys.exit("cargo anchor %d" % s.count(old))
s = s.replace(old, new)
io.open(CARGO, "w", encoding="utf-8").write(s)
print("patched Cargo.toml cuda feature (+apxinf-tokenizer)")

s = io.open(RUNNER, encoding="utf-8").read()
for anchor in [
    'return Err(Error::Contract(format!(\n                    "Qwen3-TTS voice `{voice}` is not loaded; the fixed voice pack is `fixed_zh`"\n                )));',
    'return Err(Error::Contract(format!(\n                    "Qwen3-TTS voice pack `fixed_zh` is Chinese-only, got `{language}`"\n                )));',
]:
    if s.count(anchor) != 1:
        sys.exit("runner anchor %d for %r" % (s.count(anchor), anchor[:50]))
    s = s.replace(anchor, anchor.replace("Error::Contract", "Error::Other"))
io.open(RUNNER, "w", encoding="utf-8").write(s)
print("patched runner error kinds")
