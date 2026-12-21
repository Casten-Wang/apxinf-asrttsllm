#!/usr/bin/env python3
"""POST every wav in the frozen corpus to :8101/transcribe and dump texts.

usage: probe_asr.py <label>
Writes /tmp/asr_gelu_eval/texts_<label>.json and prints a per-file table.
"""
import base64
import json
import pathlib
import sys
import time

import requests

CORPUS = pathlib.Path("/tmp/asr_gelu_eval/wav16k")
URL = "http://127.0.0.1:8101/transcribe"


def main() -> int:
    label = sys.argv[1]
    health = requests.get("http://127.0.0.1:8101/health", timeout=10)
    print(f"health: {health.status_code} {health.text.strip()}")
    out = {"label": label, "health_status": health.status_code, "items": []}
    for wav in sorted(CORPUS.glob("*.wav")):
        b64 = base64.b64encode(wav.read_bytes()).decode()
        t0 = time.perf_counter()
        r = requests.post(URL, json={"wav_b64": b64, "sample_rate": 16000}, timeout=600)
        dt = time.perf_counter() - t0
        payload = r.json() if r.ok else {"error": r.text}
        text = payload.get("text", "")
        out["items"].append(
            {
                "wav": wav.name,
                "status": r.status_code,
                "text": text,
                "asr_ms": payload.get("asr_ms"),
                "wall_ms": round(dt * 1000, 1),
                "valid_tokens": payload.get("valid_tokens"),
                "stopped_reason": payload.get("stopped_reason"),
            }
        )
        print(f"[{r.status_code}] {wav.name:22s} {dt * 1000:8.0f}ms  {text}")
    dst = pathlib.Path(f"/tmp/asr_gelu_eval/texts_{label}.json")
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=2))
    print(f"-> {dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
