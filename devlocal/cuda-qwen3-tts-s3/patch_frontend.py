import io, sys

P = "cuda_qwen3_tts/frontend.rs"
s = io.open(P, encoding="utf-8").read()

# 1. doc block: correct the layout description.
old = """//! ```text
//! [ prefix (9)
//! | project(text[ref_body ++ body]) ++ tts_eos,  + codec_pad  (ref+text+1)
//! | ref_codec (67) ++ (tts_pad + codec_bos)                   (68) ]
//! ```"""
new = """//! ```text
//! [ prefix (9)
//! | project(text[ref_body ++ body]) + codec_pad               (ref+text)
//! | tts_eos + codec_pad                                       (1)
//! | codec_bos + tts_pad                                       (1)
//! | ref_codec (67 rows) + tts_pad                             (67) ]
//! ```
//!
//! The codec block is `[codec_bos; ref_code] + tts_pad`, i.e. the BOS row
//! comes *first* and every codec row takes the pad add — see
//! `generate_icl_prompt`, which builds `codec_embed = cat([codec_bos], ref)`
//! and then `codec_embed + tts_pad_embed`."""
if s.count(old) != 1:
    sys.exit("doc anchor %d" % s.count(old))
s = s.replace(old, new)

# 2. pack: keep tts_eos alongside tts_pad.
old = """    tts_pad: Vec<f32>,
    ref_codec: Vec<f32>,"""
new = """    tts_pad: Vec<f32>,
    tts_eos: Vec<f32>,
    ref_codec: Vec<f32>,"""
if s.count(old) != 1:
    sys.exit("field anchor %d" % s.count(old))
s = s.replace(old, new)

old = """            tts_pad: Self::read_bits(&path.join("tts_pad.bf16"), 1)?,"""
new = """            tts_pad: Self::read_bits(&path.join("tts_pad.bf16"), 1)?,
            tts_eos: Self::read_bits(&path.join("tts_eos.bf16"), 1)?,"""
if s.count(old) != 1:
    sys.exit("load anchor %d" % s.count(old))
s = s.replace(old, new)

# 3. assemble: correct row order and pad adds.
old = """        for slot in 0..TXT_HIDDEN {
            out.push(self.codec_pad[slot]);
        }
        out.extend_from_slice(&self.ref_codec);
        for slot in 0..TXT_HIDDEN {
            out.push(self.tts_pad[slot] + self.codec_bos[slot]);
        }"""
new = """        // tts_eos over codec_pad.
        for slot in 0..TXT_HIDDEN {
            out.push(self.tts_eos[slot] + self.codec_pad[slot]);
        }
        // codec block: BOS first, then the reference frames, all + tts_pad.
        for slot in 0..TXT_HIDDEN {
            out.push(self.codec_bos[slot] + self.tts_pad[slot]);
        }
        for row in 0..self.ref_codec_rows {
            let base = row * TXT_HIDDEN;
            for slot in 0..TXT_HIDDEN {
                out.push(self.ref_codec[base + slot] + self.tts_pad[slot]);
            }
        }"""
if s.count(old) != 1:
    sys.exit("assemble anchor %d" % s.count(old))
s = s.replace(old, new)

io.open(P, "w", encoding="utf-8").write(s)
print("fixed codec block order + tts_eos row")
