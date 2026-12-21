import io, sys

W = "crates/apxinf-model/src/qwen3_tts/weights.rs"
M = "crates/apxinf-model/src/qwen3_tts/model.rs"


def patch(path, pairs):
    s = io.open(path, encoding="utf-8").read()
    for old, new, note in pairs:
        if s.count(old) != 1:
            sys.exit("%s: anchor %r matched %d (%s)" % (path, old[:50], s.count(old), note))
        s = s.replace(old, new)
        print("patched %s: %s" % (path, note))
    io.open(path, "w", encoding="utf-8").write(s)


patch(W, [
    (
        "    /// Fusion switches fixed at construction; see [`Switches`].\n    switches: Switches,\n}",
        "    /// Fusion switches fixed at construction; see [`Switches`].\n"
        "    switches: Switches,\n"
        "    /// Host copies of the 16 codebook tables (`codec.embed.w` then\n"
        "    /// `predictor.embed.0..15.w`). `get` removes the host copy it uploads,\n"
        "    /// so the per-frame host-side code sum keeps its own references.\n"
        "    codebooks: Vec<Tensor>,\n}",
        "codebooks field",
    ),
    (
        "        let convert_elapsed = t_convert.elapsed();",
        """        // The per-frame talker step input sums the 16 codebook embeddings on
        // the host (no device round trip); keep those tables out of the
        // upload-then-drop rotation `get` performs.
        let mut codebooks: Vec<Tensor> = Vec::with_capacity(FRAME_CODES);
        codebooks.push(
            host.get("codec.embed.w")
                .ok_or_else(|| Error::Other("codec.embed.w missing at load".into()))?
                .clone(),
        );
        for group in 0..PRED_GROUPS {
            let key = format!("predictor.embed.{group}.w");
            codebooks.push(
                host.get(&key)
                    .ok_or_else(|| Error::Other(format!("{key} missing at load")))?
                    .clone(),
            );
        }

        let convert_elapsed = t_convert.elapsed();""",
        "retain codebook host copies",
    ),
    (
        "            upload_elapsed: Duration::ZERO,\n            switches,\n        })",
        "            upload_elapsed: Duration::ZERO,\n            switches,\n            codebooks,\n        })",
        "construct codebooks",
    ),
    (
        "    pub fn host(&self, key: &str) -> Result<&Tensor> {",
        """    /// Host codebook table for one code group: group 0 is the talker
    /// `codec_embedding`, group `g + 1` is predictor table `g`.
    pub fn codebook(&self, group: usize) -> Result<&Tensor> {
        self.codebooks
            .get(group)
            .ok_or_else(|| Error::Other(format!("codebook group {group} out of range")))
    }

    pub fn host(&self, key: &str) -> Result<&Tensor> {""",
        "codebook accessor",
    ),
])

patch(M, [
    (
        """            let key = if group == 0 {
                "codec.embed.w".to_owned()
            } else {
                format!("predictor.embed.{}.w", group - 1)
            };
            let table = weights.host(&key)?;""",
        """            let table = weights.codebook(group)?;""",
        "frame sum uses retained codebooks",
    ),
])
