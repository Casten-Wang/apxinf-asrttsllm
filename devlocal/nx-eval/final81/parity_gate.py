#!/usr/bin/env python3
"""Quick NX native parity gate for builds/asr_r4 and builds/tts_r4."""
import hashlib
import json
import os
import sys
import time
import wave
from pathlib import Path

import numpy as np

ROOT = Path("/home/wwxq/apxopt/results/nx_eval_953de4")
PY_ROOT = str(ROOT / "apps" / "Joint81" / "python")
ASR_SO = str(ROOT / "builds" / "asr_r4" / "lib")
TTS_SO = str(ROOT / "builds" / "tts_r4" / "lib")


def read_wav_f32(path):
    with wave.open(str(path), "rb") as wf:
        assert wf.getframerate() == 16000
        raw = wf.readframes(wf.getnframes())
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) * (1.0 / 32768.0)


def norm(s):
    import re, unicodedata
    s = unicodedata.normalize("NFKC", s or "").casefold()
    return re.sub(r"[\s\W_]+", "", s)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "asr"
    if mode == "asr":
        os.environ["APXINF_ASR_TIED_EMBED"] = "1"
        os.environ["APXINF_ASR_PACKED_GEMV"] = "lm_single"
        os.environ["APXINF_QWEN3ASR_OPT"] = "1"
        sys.path.insert(0, PY_ROOT)
        sys.path.insert(0, ASR_SO)
        from apxinf.policies.impls.qwen3_asr import Qwen3AsrPolicy
        t0 = time.perf_counter()
        pol = Qwen3AsrPolicy.from_pretrained(
            "/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-0.6B-apxinf",
            language="Chinese",
            tokenizer_dir="/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-1.7B-hf",
        )
        # Warmup
        _ = pol.transcribe(np.zeros(16000, dtype=np.float32))
        print(f"[asr_r4] loaded in {time.perf_counter()-t0:.2f}s", flush=True)
        cat = json.loads((ROOT / "catalog12.json").read_text())
        cases = cat if isinstance(cat, list) else cat["cases"]
        # Two passes across all 12 variable-length clips to measure steady StageSession reuse!
        for p_idx in (1, 2):
            times = []
            ok = 0
            for c in cases:
                wav = ROOT / "inputs12" / Path(c["path"]).name
                x = read_wav_f32(wav)
                t1 = time.perf_counter()
                res = pol.transcribe(x)
                ms = (time.perf_counter() - t1) * 1000.0
                times.append(ms)
                got = (res.get("text") or "").strip()
                ref = c.get("ref") or c.get("text") or ""
                match = norm(got) == norm(ref)
                ok += int(match)
                if p_idx == 2 or not match:
                    print(f"[asr_r4 p{p_idx}] {c['id']} {ms:6.1f}ms ok={match} got={got!r}", flush=True)
            print(f"[asr_r4 p{p_idx}] exact={ok}/{len(cases)} mean_ms={sum(times)/len(times):.1f}", flush=True)
            assert ok == len(cases), f"ASR mismatch on pass {p_idx}"
    elif mode == "tts":
        sys.path.insert(0, TTS_SO)
        import apxinf_py
        t0 = time.perf_counter()
        runner = apxinf_py.SpeechRunner.from_pretrained(
            "/home/wwxq/models/Qwen3-TTS-12Hz-1.7B-int8",
            device="cuda:0",
            model_name="cuda_qwen3_tts",
        )
        runner.speak_stream("你好，我是你的语音助手，很高兴为你提供帮助。", lambda _c: None, max_seconds=8.0)
        print(f"[tts_r4] loaded in {time.perf_counter()-t0:.2f}s", flush=True)
        texts = json.loads((ROOT / "probe_window_texts_actual.json").read_text())
        base3 = json.loads((ROOT / "runs" / "probe-actual-base3" / "summary.json").read_text())
        sch5 = json.loads((ROOT / "runs" / "probe-actual-sch5" / "summary.json").read_text())
        test_indices = [0, 1, 12, 26, 29]
        # Pass A: per-request "1,1,1,1,2,3" -> check early chunk arrivals & PCM sha vs sch5
        # Pass B: per-request "default" -> check byte-exact PCM sha vs base3!
        for label, req_sched, ref_list in [
            ("sch5", "1,1,1,1,2,3", sch5),
            ("default", "default", base3),
        ]:
            exact = 0
            for idx in test_indices:
                txt = texts[idx]
                os.environ["APXINF_QWEN3TTS_REQ_WINDOW_SCHEDULE"] = req_sched
                buf = bytearray()
                stamps = []
                t1 = time.perf_counter()
                def sink(arr):
                    pcm = np.clip(np.asarray(arr, dtype=np.float32), -1.0, 1.0)
                    raw = (pcm * 32767.0).astype("<i2").tobytes()
                    buf.extend(raw)
                    stamps.append((round((time.perf_counter() - t1) * 1000.0, 1), len(buf) // 48))
                try:
                    out = runner.speak_stream(txt, sink, max_seconds=min(20.0, 1.0 + 0.6 * len(txt)))
                finally:
                    os.environ.pop("APXINF_QWEN3TTS_REQ_WINDOW_SCHEDULE", None)
                sha = hashlib.sha256(bytes(buf)).hexdigest()
                match = sha == ref_list[idx]["sha"]
                exact += int(match)
                print(
                    f"[tts_r4 {label}] idx={idx:2d} complete={out.get('complete')} exact_sha={match} "
                    f"chunks0..4={stamps[:5]} wall={round((time.perf_counter()-t1)*1000.0,1)}ms",
                    flush=True,
                )
            print(f"[tts_r4 {label}] exact_sha={exact}/{len(test_indices)}", flush=True)
            assert exact == len(test_indices), f"TTS {label} sha mismatch ({exact}/{len(test_indices)})"


if __name__ == "__main__":
    main()
