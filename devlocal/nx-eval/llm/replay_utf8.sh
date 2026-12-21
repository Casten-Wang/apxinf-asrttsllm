#!/usr/bin/env bash
# CPU only, offline. Arguments are the staged build directory and tokenizer JSON.
set -euo pipefail
out=$(cd "${1:?Usage: bash replay_utf8.sh STAGED_BUILD TOKENIZER_JSON}" && pwd)
tok=${2:?provide MiniCPM5-2B-int8/tokenizer.json}
export CARGO_TARGET_DIR=${CARGO_TARGET_DIR:-$out/target}
work=$(mktemp -d "$out/replay.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
mkdir "$work/src"
cp "$out/src/llm-server/src/stream_text.rs" "$work/src/"
cp "$out/src/llm-server/Cargo.lock" "$work/"
cat > "$work/Cargo.toml" <<'TOML'
[workspace]
[package]
name = "replay"
version = "0.1.0"
edition = "2021"
[dependencies]
tokenizers = "=0.20.4"
TOML
cat > "$work/src/main.rs" <<'RS'
mod stream_text;
fn main() {
    let tok = tokenizers::Tokenizer::from_file(std::env::args_os().nth(1).unwrap()).unwrap();
    let mut cuts = 0;
    for s in ["维生素C；猕猴桃酸甜可口，", "维生素C；樱桃酸甜可口，", "打盹。它偶尔", "打盹，偶尔", "😋苹果🍎", "𠮷野家", "�字��", ""] {
        let ids = tok.encode(s, false).unwrap().get_ids().to_vec();
        let mut legacy = String::new();
        let mut previous = String::new();
        for i in 1..=ids.len() {
            let full = tok.decode(&ids[..i], true).unwrap();
            let delta = full.strip_prefix(&previous).unwrap_or("");
            legacy += delta;
            if !delta.is_empty() || full.len() > previous.len() { previous = full; }
        }
        for cut in 0..=ids.len() {
            let mut text = stream_text::StreamText::default();
            let mut output = String::new();
            for end in 1..=cut {
                let (first, delta) = text.push(tok.decode(&ids[..end], true).unwrap()).unwrap();
                if !delta.is_empty() { assert_eq!(first, output.is_empty()); }
                output += delta;
                assert!(s.starts_with(&output), "provisional text leaked: {output:?}");
            }
            output += text.finish().1;
            assert_eq!(output, tok.decode(&ids[..cut], true).unwrap());
            if cut == ids.len() { assert_eq!(output, s); }
            cuts += 1;
        }
        if s.contains("猕猴桃") { assert_eq!(legacy, "维生素C；�桃酸甜可口，"); }
        println!("{ids:?}  old={legacy:?}  patched={s:?}");
    }
    println!("PASS {cuts} full or truncated generations");
}
RS
cargo run --quiet --offline --manifest-path "$work/Cargo.toml" -- "$tok"
