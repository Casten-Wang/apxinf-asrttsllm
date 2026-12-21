import io, sys

P = "crates/apxinf-model/src/cuda_qwen3_tts/model_runner/mod.rs"
s = io.open(P, encoding="utf-8").read()

old = """        let t_start = Instant::now();
        let body = self.frontend.body_ids(request.text)?;"""
new = """        let t_start = Instant::now();
        let body = match std::env::var("APXINF_QWEN3TTS_BODY_IDS") {
            Ok(spec) => spec
                .split(',')
                .filter(|part| !part.trim().is_empty())
                .map(|part| {
                    part.trim()
                        .parse::<i32>()
                        .map_err(|e| Error::Other(format!("BODY_IDS: {e}")))
                })
                .collect::<Result<Vec<i32>>>()?,
            Err(_) => self.frontend.body_ids(request.text)?,
        };"""
if s.count(old) != 1:
    sys.exit("body anchor %d" % s.count(old))
s = s.replace(old, new)

old = """        let (prompt_rows, matrix) = self.frontend.prefill_matrix(&projected, text_len);
        let bits = to_bf16(&matrix);"""
new = """        let (prompt_rows, matrix) = self.frontend.prefill_matrix(&projected, text_len);
        let bits = to_bf16(&matrix);
        if let Ok(path) = std::env::var("APXINF_QWEN3TTS_DUMP_PREFILL") {
            let raw: Vec<u8> = bits.iter().flat_map(|b| b.to_le_bytes()).collect();
            std::fs::write(&path, &raw)
                .map_err(|e| Error::Other(format!("dump prefill {path}: {e}")))?;
            eprintln!("[qwen3-tts] dumped prefill {prompt_rows}x2048 -> {path}");
        }"""
if s.count(old) != 1:
    sys.exit("dump anchor %d" % s.count(old))
s = s.replace(old, new)

io.open(P, "w", encoding="utf-8").write(s)
print("patched runner: body-id override + prefill dump")
