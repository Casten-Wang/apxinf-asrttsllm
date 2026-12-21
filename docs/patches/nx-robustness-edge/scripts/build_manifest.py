#!/usr/bin/env python3
"""Build docs/assets/edge_protocol_manifest.json from suite sources + results."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from typing import Any, Dict, List

PROTOCOL_DESCRIPTIONS = {
    "malformed_unknown_empty_controls": "malformed JSON strings, empty/whitespace/NUL payloads, unknown/empty/end_of_speech/reset controls, zero-length binary frame; same-conn liveness + recovery turn",
    "non_dict_json:[]": "valid JSON array [] on control channel (pre-fix AttributeError in handle_control)",
    "non_dict_json:\"str\"": "valid JSON string on control channel",
    "non_dict_json:null": "valid JSON null on control channel",
    "non_dict_json:42": "valid JSON number on control channel",
    "non_dict_json:true": "valid JSON boolean on control channel",
    "wrong_type_text_turn:int": "text_turn with numeric text=123",
    "wrong_type_text_turn:list": "text_turn with list text=[\"x\"]",
    "odd_chunks_3B_unpaced": "PCM streamed in 3-byte chunks without pacing (odd byte boundary)",
    "chunk_pattern_1_2_3_5_7_257_paced": "PCM streamed with irregular byte pattern [1,2,3,5,7,257] at real-time pace",
    "odd_chunks_257B_unpaced": "PCM streamed in 257-byte chunks without pacing",
    "odd_prefix_101B_then_reset_then_normal": "101-byte odd truncated frame, then reset control, then normal turn (byte tail cleared)",
    "large_silence_frame_262144B": "single 256 KiB binary silence PCM frame",
    "oversized_silence_frame_17825792B": "single 17 MiB binary frame > websockets/uvicorn max_size (16 MiB), expected close 1009",
    "disconnect_mid_pcm": "client WS closed while streaming PCM; server must recover for subsequent clients",
    "disconnect_after_eos_thinking": "client WS closed after EOS while LLM thinking; server must cancel/recover",
    "disconnect_after_first_pcm_speaking": "client WS closed after first TTS PCM chunk; server must cancel/recover",
    "concurrent_clients_2": "2 concurrent WS clients each sending a turn",
    "concurrent_clients_4": "4 concurrent WS clients each sending a turn",
    "repeated_disconnects_12": "12 repeated WS connect/abort cycles; fd/thread/RSS snapshot",
    "burst_unpaced_512s_pcm_then_eos": "unpaced burst of 512-byte PCM frames followed by EOS",
    "idle_then_turn": "WS connection idles >75 s then sends a turn",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/tmp/nx_edge_20261218")
    ap.add_argument("--out", default="/Users/wwxq/Documents/ApxInf_December/docs/assets/edge_protocol_manifest.json")
    a = ap.parse_args()
    wav_manifest = json.load(open(os.path.join(a.work, "edge_wavs_manifest.json"), encoding="utf-8"))
    summary_path = os.path.join(a.work, "results", "analysis", "summary.json")
    summary = json.load(open(summary_path, encoding="utf-8")) if os.path.exists(summary_path) else {}
    cleanup_path = os.path.join(a.work, "cleanup_evidence.json")
    cleanup = json.load(open(cleanup_path, encoding="utf-8")) if os.path.exists(cleanup_path) else None
    scripts = {}
    for fn in ("edge_gen.py", "edge_probe.py", "edge_matrix.py", "protocol_tests.py",
               "soak.py", "audio_analysis.py", "edge_driver.py", "combined_text_endpoint_ttsfix.patch"):
        p = os.path.join(a.work, fn)
        if os.path.exists(p):
            scripts[fn] = {"bytes": os.path.getsize(p),
                           "sha256": hashlib.sha256(open(p, "rb").read()).hexdigest()}
    proto_tests: List[Dict[str, str]] = []
    for key in ("proto_pre", "proto_post"):
        for t in (summary.get(key) or {}).get("tests", []):
            name = t.get("name") or ""
            if any(p["name"] == name for p in proto_tests):
                continue
            proto_tests.append({"name": name, "description": PROTOCOL_DESCRIPTIONS.get(name, "")})
    soak = summary.get("soak") or {}
    audio_corr_path = os.path.join(a.work, "results", "analysis", "audio_corrected.json")
    audio = json.load(open(audio_corr_path, encoding="utf-8")) if os.path.exists(audio_corr_path) else (summary.get("audio") or {})
    out: Dict[str, Any] = {
        "suite": "nx-edge-protocol-soak",
        "date": "2026-12-18",
        "generated": "2026-12-18",
        "platform": "Orin NX 16GB (ssh nx, nx_locked.sh serialized lock)",
        "isolated_ports": [18400, 18401, 18402, 18403, 18404],
        "reserved_production_ports_untouched": [8100, 8101, 8102, 8103, 8104],
        "variants": {
            "A": {
                "patches": "base (none)",
                "env": {
                    "LLM_STOP_DURING_TTS": "0", "TTS_TEXT_SAFE": "1", "TTS_TRIM_LEAD": "1",
                    "TTS_RETRY_SILENT": "1", "APXINF_QWEN3TTS_STREAM_FRAMES": "1",
                    "APXINF_QWEN3TTS_MAX_WINDOW": "16",
                },
            },
            "E": {
                "patches": "gateway_session_orchestrator + asr_worker_raw_pcm + gateway_spec_turn + gateway_llm_hold + gateway_clause_split + combined gateway_text_endpoint/tts_punct",
                "env": {
                    "APXINF_QWEN3TTS_STREAM_FRAMES": "2", "APXINF_QWEN3TTS_MAX_WINDOW": "3",
                    "VAD_SPEC_TURN": "1", "VAD_SPEC_TURN_MIN_SILENCE": "8",
                    "SPEC_PCM_MAX_BYTES": "96000", "SPEC_MAX_CLAUSES": "1",
                    "VAD_SPEC_ASR_FRAMES": "2", "VAD_TEXT_ENDPOINT": "1",
                    "TTS_TEXT_SAFE": "1", "TTS_TRIM_LEAD": "1", "TTS_RETRY_SILENT": "1",
                    "TTS_PUNCT_DEDUP": "1", "LLM_STOP_DURING_TTS": "1",
                    "LLM_STOP_HOLD_CLAUSE": "1", "CLAUSE_NEXT_MIN_CHARS": "8",
                    "CLAUSE_NEXT_SOFT_MIN_CHARS": "4", "CLAUSE_CONT_PUNCT": "1",
                },
            },
            "G": {
                "patches": "E + docs/patches/nx-robustness-edge/gateway_edge_robustness.patch",
                "env": {"EDGE_WS_GUARD": "1", "EDGE_PCM_ALIGN": "1", "EDGE_MAX_BUFFER_SECONDS": "28"},
            },
        },
        "edge_inputs": {
            "generator": "docs/patches/nx-robustness-edge/edge_gen.py",
            "probe_sr": wav_manifest.get("sr"),
            "wavs": wav_manifest.get("wavs", []),
        },
        "protocol_tests": {
            "script": "protocol_tests.py",
            "tests": proto_tests,
        },
        "soak_workload": {
            "script": "soak.py",
            "variant": soak.get("variant", "E"),
            "target_seconds": soak.get("target_seconds"),
            "elapsed_s": soak.get("elapsed_s"),
            "n_turns": soak.get("n_turns"),
            "turn_order": [t.get("name") for t in soak.get("turns", [])],
        },
        "results_summary": {
            "edge": {
                k: {
                    "n": (summary.get(k) or {}).get("agg", {}).get("n"),
                    "n_gate_pass": (summary.get(k) or {}).get("agg", {}).get("n_gate_pass_recomputed"),
                    "n_error": (summary.get(k) or {}).get("agg", {}).get("n_error"),
                    "failed": [r.get("name") for r in (summary.get(k) or {}).get("rows", []) if not r.get("gate_pass")],
                    "agg": (summary.get(k) or {}).get("agg"),
                }
                for k in ("edge_A", "edge_E", "edge_G") if k in summary
            },
            "protocol": {
                k: {kk: (summary.get(k) or {}).get(kk) for kk in (
                    "n_tests", "n_pass", "n_pass_with_guard", "n_alive_same_conn",
                    "n_exceptions", "log_push") if kk in (summary.get(k) or {})}
                for k in ("proto_pre", "proto_post") if k in summary
            },
            "soak": {kk: (summary.get("soak") or {}).get(kk) for kk in (
                "variant", "n_turns", "elapsed_s", "target_seconds", "n_gate_pass",
                "n_gate_fail", "gate_fail_indices", "n_replay_strict_pass",
                "n_replay_strict_fail", "replay_fail_indices", "metrics",
                "asr_exact_norm_rate", "log_totals", "sysmon",
                "drift_first_vs_last_third", "health_end") if kk in (summary.get("soak") or {})},
            "audio": {
                "n": audio.get("n"),
                "sr": audio.get("sr"),
                "cer_note": audio.get("source"),
                "rows": [
                    {kk: r.get(kk) for kk in (
                        "label", "path", "category", "duration_s", "bytes", "peak_dbfs",
                        "clip_frac", "rms_dbfs", "dc_offset", "silence_ratio",
                        "leading_silence_ms", "trailing_silence_ms",
                        "internal_pauses_ms", "internal_gap_count_ge_300ms",
                        "dup_prefix", "expected_text_vs_llm", "asr_error",
                        "asr_cer_vs_llm", "asr_exact_norm_vs_llm",
                        "response_source") if kk in r}
                    | {"asr_text": (r.get("asr_roundtrip") or {}).get("text")}
                    for r in audio.get("rows", [])
                ],
            },
        },
        "audio_deliverables": [
            "docs/assets/audio/edge_protocol/E_e15_base_weather_q.wav",
            "docs/assets/audio/edge_protocol/E_e08_two_q_contig.wav",
            "docs/assets/audio/edge_protocol/E_e10_self_correct_natural.wav",
            "docs/assets/audio/edge_protocol/E_e09_two_q_pause400_false_cut.wav",
            "docs/assets/audio/edge_protocol/G_e06_ultralong_capped.wav",
        ],
        "result_files": {
            "report": "docs/REPORT-2026-1218-NX-edge-protocol-soak.md",
            "patch": "docs/patches/nx-robustness-edge/gateway_edge_robustness.patch",
            "patch_readme": "docs/patches/nx-robustness-edge/README.md",
            "audio": "docs/assets/audio/edge_protocol/",
        },
        "scripts_provenance": scripts,
        "cleanup_evidence": cleanup,
    }
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    print("wrote", a.out, os.path.getsize(a.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
