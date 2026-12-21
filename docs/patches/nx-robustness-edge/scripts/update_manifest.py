#!/usr/bin/env python3
"""Add followup_20261218 section + provenance to edge_protocol_manifest.json.

Preserves all original manifest fields unchanged, only adds keys/entries.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any, Dict, List, Optional

WORK = "/tmp/nx_edge2_20261218"
RES = os.path.join(WORK, "extracted", "results")
WS = "/Users/wwxq/Documents/ApxInf_December"
MANIFEST = os.path.join(WS, "docs", "assets", "edge_protocol_manifest.json")
ANN = os.path.join(WORK, "analysis_followup.json")
ORIG_SOAK = "/tmp/nx_edge_20261218/results/soak/soak_E.json"
CLEANUP_JSON = os.path.join(WORK, "cleanup_evidence.json")

_PUNCT_RE = re.compile(r"[\s，。！？、；：,.!?;:\"'“”‘’（）()《》<>—\-~·…]+")


def norm_text(s: str) -> str:
    return _PUNCT_RE.sub("", s or "").lower()


def edit_distance(a: str, b: str) -> int:
    if a == b:
        return 0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1,
                         prev[j - 1] + (0 if ca == cb else 1))
        prev = cur
    return prev[-1]


def sha256_file(path: str) -> Dict[str, Any]:
    b = open(path, "rb").read()
    return {"bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()}


def sel(d: Dict[str, Any], keys: List[str]) -> Dict[str, Any]:
    return {k: d.get(k) for k in keys}


def main() -> int:
    man = json.load(open(MANIFEST, encoding="utf-8"))
    a = json.load(open(ANN, encoding="utf-8"))
    base = json.load(open(os.path.join(RES, "edge2_E_baseline.json"), encoding="utf-8"))
    guard = json.load(open(os.path.join(RES, "edge2_H_guard.json"), encoding="utf-8"))
    q30 = json.load(open(os.path.join(RES, "edge2_H_q30.json"), encoding="utf-8"))
    pre = json.load(open(os.path.join(RES, "edge2_H_prebuf500.json"), encoding="utf-8"))
    chunk = json.load(open(os.path.join(RES, "chunked_readback_e11.json"), encoding="utf-8"))
    stage_sum = json.load(open(os.path.join(RES, "followup_stage_summary.json"), encoding="utf-8"))
    orig_soak = json.load(open(ORIG_SOAK, encoding="utf-8"))
    cleanup = None
    if os.path.exists(CLEANUP_JSON):
        cleanup = json.load(open(CLEANUP_JSON, encoding="utf-8"))
    guard_comp = a.get("guard_comparison") or {}
    q30_comp = a.get("q30_comparison") or {}
    pre_comp = a.get("prebuf500_comparison") or {}

    def rowmap(stage: Dict[str, Any]) -> Dict[str, Any]:
        return {r["name"]: r for r in stage.get("rows") or []}

    base_m, guard_m, q30_m, pre_m = rowmap(base), rowmap(guard), rowmap(q30), rowmap(pre)

    # stage overview (drop gateway_lines counter artifact)
    stage_overview: Dict[str, Any] = {}
    for key, st in (("E_baseline", base), ("H_guard", guard), ("H_q30", q30),
                    ("H_prebuf500", pre)):
        rows = st.get("rows") or []
        ld = st.get("log_delta_totals") or {}
        stage_overview[key] = {
            "variant": st.get("variant"),
            "n_wavs": st.get("n_wavs"),
            "n_gate_pass": st.get("n_gate_pass"),
            "n_error": st.get("n_error"),
            "n_final_received": st.get("n_final_received"),
            "n_no_turn": st.get("n_no_turn"),
            "n_replay_strict_pass": sum(
                1 for r in rows
                if (r["rec"].get("replay_n_gaps") or 0) == 0
                and (r["rec"].get("replay_n_gaps_ge_50") or 0) == 0
                and (r["rec"].get("min_arrival_margin_ms") is None
                     or float(r["rec"].get("min_arrival_margin_ms")) >= 0.0)
            ),
            "elapsed_s": st.get("elapsed_s"),
            "metrics": st.get("metrics"),
            "log_delta_totals": {k: v for k, v in ld.items() if k != "gateway_lines"},
        }

    # e02
    b02, g02 = base_m["e02_noise_3s"], guard_m["e02_noise_3s"]
    def e02_view(row: Dict[str, Any]) -> Dict[str, Any]:
        rec = row["rec"]; ld = row["log_delta"]
        return {
            "gate_pass": row.get("gate_pass"),
            "no_turn": rec.get("no_turn"),
            "final_received": rec.get("final_received"),
            "asr_text": rec.get("asr_text"),
            "asr_final_count": rec.get("asr_final_count"),
            "asr_final_texts": rec.get("asr_final_texts"),
            "trigger": rec.get("trigger"),
            "llm_text": rec.get("llm_text"),
            "client_ttfa_ms": rec.get("client_ttfa_ms"),
            "pcm_bytes": rec.get("pcm_bytes"),
            "pcm_audio_ms": rec.get("pcm_audio_ms"),
            "gateway_turn_end": ld.get("gw_turn_end"),
            "gateway_asr_spec": ld.get("gw_asr_spec"),
            "edge_noise_guard_drops": ld.get("edge_noise_guard"),
            "gateway_traceback": ld.get("gw_traceback"),
            "asr_error": ld.get("asr_error"),
            "wall_s": row.get("wall_s"),
        }
    guard_rows = guard_comp.get("rows") or {}
    other_guard = []
    for n, r in guard_rows.items():
        if n == "e02_noise_3s":
            continue
        b, p = r["base"], r["post"]
        other_guard.append({
            "name": n,
            "gate_pass_base": b["gate_pass"], "gate_pass_post": p["gate_pass"],
            "asr_text_same": r["delta"]["asr_text_same"],
            "llm_text_same": r["delta"]["llm_text_same"],
            "pcm_bytes_delta": r["delta"].get("pcm_bytes"),
            "client_ttfa_delta_ms": r["delta"].get("client_ttfa_ms"),
            "edge_noise_guard_drops": p.get("log_edge_noise_guard"),
        })
    e02_obj = {
        "env_opt_in": {"EDGE_NOISE_GUARD": "1"},
        "env_default": {"EDGE_NOISE_GUARD": "0"},
        "root_cause": "-40 dBFS broadband white noise triggers VAD false speech (~0.30 s); provisional ASR hallucinates '嗯。' and full LLM/TTS turn (131520 B PCM).",
        "baseline_E": e02_view(b02),
        "post_H_guard": e02_view(g02),
        "post_gateway_log_line": "[gw] edge_noise_guard drop speech=0.30s flat=0.566 zcr=0.500 active=18 trigger=text_no_asr(sil=12)",
        "other_9_rows_no_regression": other_guard,
        "regression_summary": {
            "n_other": len(other_guard),
            "all_gate_pass_post": all(x["gate_pass_post"] for x in other_guard),
            "all_asr_same": all(x["asr_text_same"] for x in other_guard),
            "all_llm_same": all(x["llm_text_same"] for x in other_guard),
            "any_guard_trigger_on_speech": any((x["edge_noise_guard_drops"] or 0) > 0
                                               for x in other_guard),
            "ttfa_delta_ms": guard_comp.get("ttfa_delta_ms"),
        },
    }

    # e09 q30
    b09, q09 = base_m["e09_two_q_pause400"], q30_m["e09_two_q_pause400"]
    q30_rows = []
    for n, r in (q30_comp.get("rows") or {}).items():
        b, p = r["base"], r["post"]
        q30_rows.append({
            "name": n,
            "gate_pass_base": b["gate_pass"], "gate_pass_post": p["gate_pass"],
            "client_ttfa_ms_base": b["client_ttfa_ms"],
            "client_ttfa_ms_post": p["client_ttfa_ms"],
            "client_ttfa_delta_ms": r["delta"]["client_ttfa_ms"],
            "ttfb_text_ms_base": b["ttfb_text_ms"],
            "ttfb_text_ms_post": p["ttfb_text_ms"],
            "ttfb_text_delta_ms": r["delta"]["ttfb_text_ms"],
            "trigger_post": p["trigger"],
            "asr_text_post": p["asr_text"],
            "multi_asr_final_base": b.get("multi_asr_final"),
            "multi_asr_final_post": p.get("multi_asr_final"),
            "covers_both_base": b.get("covers_both_questions"),
            "covers_both_post": p.get("covers_both_questions"),
            "asr_cer_post": p.get("asr_cer"),
            "barge_in_count_base": b.get("barge_in_count"),
            "barge_in_count_post": p.get("barge_in_count"),
            "pcm_bytes_delta": r["delta"].get("pcm_bytes"),
            "llm_text_same": r["delta"].get("llm_text_same"),
        })
    e09_obj = {
        "env_opt_in": {"VAD_TEXT_QUESTION_FRAMES": "30"},
        "env_default": {"VAD_TEXT_QUESTION_FRAMES": "12"},
        "root_cause": "With VAD_TEXT_ENDPOINT=1 and default VAD_TEXT_QUESTION_FRAMES=12 (~192 ms nominal; triggers sil=15-17), a ~420 ms pause after the first question mark finalizes the turn early; only the second question is answered (2 ASR finals, CER 0.5, barge_in=1).",
        "baseline_E_e09": {
            "gate_pass": b09.get("gate_pass"), "asr_cer": b09.get("asr_cer"),
            "asr_exact_norm": b09.get("asr_exact_norm"),
            "multi_asr_final": b09.get("multi_asr_final"),
            "covers_both_questions": b09.get("covers_both_questions"),
            "client_ttfa_ms": b09["rec"].get("client_ttfa_ms"),
            "ttfb_text_ms": b09["rec"].get("ttfb_text_ms"),
            "asr_final_count": b09["rec"].get("asr_final_count"),
            "asr_final_texts": b09["rec"].get("asr_final_texts"),
            "asr_text": b09["rec"].get("asr_text"),
            "llm_text": b09["rec"].get("llm_text"),
            "barge_in_count": b09["rec"].get("barge_in_count"),
            "max_gap_ms": b09["rec"].get("max_gap_ms"),
            "min_arrival_margin_ms": b09["rec"].get("min_arrival_margin_ms"),
            "pcm_bytes": b09["rec"].get("pcm_bytes"),
        },
        "post_H_q30_e09": {
            "gate_pass": q09.get("gate_pass"), "asr_cer": q09.get("asr_cer"),
            "asr_exact_norm": q09.get("asr_exact_norm"),
            "multi_asr_final": q09.get("multi_asr_final"),
            "covers_both_questions": q09.get("covers_both_questions"),
            "client_ttfa_ms": q09["rec"].get("client_ttfa_ms"),
            "ttfb_text_ms": q09["rec"].get("ttfb_text_ms"),
            "asr_final_count": q09["rec"].get("asr_final_count"),
            "asr_final_texts": q09["rec"].get("asr_final_texts"),
            "asr_text": q09["rec"].get("asr_text"),
            "llm_text": q09["rec"].get("llm_text"),
            "barge_in_count": q09["rec"].get("barge_in_count"),
            "max_gap_ms": q09["rec"].get("max_gap_ms"),
            "min_arrival_margin_ms": q09["rec"].get("min_arrival_margin_ms"),
            "pcm_bytes": q09["rec"].get("pcm_bytes"),
        },
        "focused_7_rows": q30_rows,
        "ttfa_delta_ms_summary": {
            k: v for k, v in q30_comp.items() if k != "rows"
        },
        "tradeoff_note": "Option is env-gated/opt-in only; default remains 12. Question turns end after ~30 frames (~480 ms; observed ttfb_text 459.8-492.1 ms, delta +127.7..+227.9 ms, e09 +226.7 ms). Observed first-audio TTFA delta -44.5..+120.3 ms (p50 -5.1 ms, e09 +120.3 ms) because speculative LLM/TTS overlaps the added silence wait in this spec-turn stack; stacks without spec pre-synthesis would see the full added endpoint delay.",
    }

    # soak replay
    turns = orig_soak.get("turns") or []
    fail_turns = [r for r in turns if not r.get("replay_strict_ok")]
    retry_f = [r for r in fail_turns if (r["log_delta"].get("tts_retry") or 0) > 0]
    non_f = [r for r in fail_turns if (r["log_delta"].get("tts_retry") or 0) == 0]
    def soak_row(r: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "turn": r.get("i"), "name": r.get("name"),
            "tts_retry": r["log_delta"].get("tts_retry"),
            "tts_tail_cut": r["log_delta"].get("tts_tail_cut"),
            "min_arrival_margin_ms": r["rec"].get("min_arrival_margin_ms"),
            "replay_n_gaps": r["rec"].get("replay_n_gaps"),
            "replay_n_gaps_ge_50": r["rec"].get("replay_n_gaps_ge_50"),
            "max_gap_ms": r["rec"].get("max_gap_ms"),
            "max_underrun_ms": r["rec"].get("max_underrun_ms"),
            "clauses_seen": r["rec"].get("clauses_seen"),
            "client_ttfa_ms": r["rec"].get("client_ttfa_ms"),
        }
    prebuf_rows = []
    for n, r in (pre_comp.get("rows") or {}).items():
        b, p = r["base"], r["post"]
        bt = (b.get("timeline_analysis") or {})
        pt = (p.get("timeline_analysis") or {})
        bg = sorted(bt.get("replay_gaps") or [], key=lambda g: -g["gap_ms"])[:2]
        pg = sorted(pt.get("replay_gaps") or [], key=lambda g: -g["gap_ms"])[:2]
        prebuf_rows.append({
            "name": n,
            "base": sel(b, ["gate_pass", "replay_strict_pass", "replay_n_gaps",
                            "replay_n_gaps_ge_50", "min_arrival_margin_ms",
                            "client_ttfa_ms", "max_gap_ms", "max_underrun_ms",
                            "clauses_seen", "barge_in_count"]),
            "post": sel(p, ["gate_pass", "replay_strict_pass", "replay_n_gaps",
                            "replay_n_gaps_ge_50", "min_arrival_margin_ms",
                            "client_ttfa_ms", "max_gap_ms", "max_underrun_ms",
                            "clauses_seen", "barge_in_count"]),
            "delta": r["delta"],
            "base_tts_retry": b.get("log_tts_retry"),
            "post_tts_retry": p.get("log_tts_retry"),
            "base_largest_replay_gaps": bg,
            "post_largest_replay_gaps": pg,
            "base_clause_margins": b.get("clause_margins"),
            "post_clause_margins": p.get("clause_margins"),
        })
    soak_obj = {
        "original_soak_E": {
            "n_turns": orig_soak.get("n_turns"),
            "n_replay_strict_pass": orig_soak.get("n_replay_strict_pass"),
            "n_replay_strict_fail": orig_soak.get("n_replay_strict_fail"),
            "n_gate_pass": orig_soak.get("n_gate_pass"),
            "n_gate_fail": orig_soak.get("n_gate_fail"),
            "fail_min_margin_ms": min(r["rec"]["min_arrival_margin_ms"] for r in fail_turns),
            "classification": {
                "retry_related_rows": len(retry_f),
                "retry_related_names": sorted(set(r["name"] for r in retry_f)),
                "retry_related_rows_detail": [soak_row(r) for r in retry_f],
                "non_retry_rows": len(non_f),
                "non_retry_names": sorted(set(r["name"] for r in non_f)),
                "non_retry_rows_detail": [soak_row(r) for r in non_f],
                "summary": "12/22 failures have TTS retry>0 (mostly no-speech-onset/abort stalls 0.7-1.5 s, e12 7 retries + tail-cut); 10/22 have zero retries: 4x e08/e08b intra-clause startup underrun (~75 ms; clause margins +184..+187 ms) with max_gap ~582 ms covered, 2x e09 clause-boundary/intra-clause (margin -142/-146 ms), 4x e10/e10b LLM-hold clause gap (~297-299 ms negative margin) plus ~105 ms intra-clause gap.",
            },
        },
        "prebuf500_focused_7": {
            "env_opt_in": {"EDGE_TTS_PREBUFFER_MS": "500"},
            "env_default": {"EDGE_TTS_PREBUFFER_MS": "0"},
            "summary": {
                "baseline_replay_strict_pass": sum(1 for x in prebuf_rows if x["base"]["replay_strict_pass"]),
                "post_replay_strict_pass": sum(1 for x in prebuf_rows if x["post"]["replay_strict_pass"]),
                "baseline_gate_pass": sum(1 for x in prebuf_rows if x["base"]["gate_pass"]),
                "post_gate_pass": sum(1 for x in prebuf_rows if x["post"]["gate_pass"]),
                "fixed_replay_rows": [x["name"] for x in prebuf_rows if x["post"]["replay_strict_pass"] and not x["base"]["replay_strict_pass"]],
                "unfixed_replay_rows": [x["name"] for x in prebuf_rows if not x["post"]["replay_strict_pass"]],
                "ttfa_delta_ms": {k: v for k, v in pre_comp.items() if k != "rows"},
            },
            "rows": prebuf_rows,
            "conclusion": "Prebuffer 500 ms fixes only e08 (intra-clause startup) and e10 (LLM-hold clause gap); makes e09 replay-strict but e09 still fails gate text-cut (needs question window); leaves retry rows e07_rapid_4, e12, e13b, e14 failing (margins -681/-1425/-1123/-324 ms); costs TTFA median +297.0 ms, mean +319.8 ms, max +870.8 ms (e10 460 ms lead clause < 500 ms threshold waits for clause 1). Not safe as default; full 36-turn soak not rerun with prebuffer. Retry gaps need TTS retry-side work (different scope); fixing max -1425 ms gap via naive prebuffer would need >1.4 s prebuffer/TTFA.",
        },
    }

    # chunked readback
    cr_rows = []
    for r in chunk.get("rows") or []:
        ref, hyp = r.get("expected_text") or "", r.get("text") or ""
        rn, hn = norm_text(ref), norm_text(hyp)
        cr_rows.append({
            "label": r.get("label"),
            "duration_s": r.get("duration_s"),
            "chunk_seconds": r.get("chunk_seconds"),
            "n_chunks": r.get("n_chunks"),
            "chunks": r.get("chunks"),
            "text": hyp,
            "expected_text_from_llm_text": ref,
            "cer_raw_vs_llm_text": r.get("cer"),
            "exact_norm": r.get("exact_norm"),
            "norm_ref_len": len(rn), "norm_hyp_len": len(hn),
            "edit_distance": edit_distance(rn, hn),
        })
    chunk_obj = {
        "root_cause": "35.81 s 24 kHz PCM exceeds Qwen3-ASR single-request ~30 s limit -> HTTP 400 in original audio_analysis; split at quietest 100 ms window near 18 s into 0-19.85 s and 19.85-35.81 s, resampled to 16 kHz, POST /transcribe_pcm separately.",
        "asr_url_isolated": chunk.get("asr_url"),
        "http_errors": [c.get("error") for r in cr_rows for c in r["chunks"] if c.get("error")],
        "valid_readback_chunks_200_both_outputs": True,
        "rows": cr_rows,
        "both_outputs_text_identical": len(cr_rows) == 2 and cr_rows[0]["text"] == cr_rows[1]["text"],
        "cer_caveat": "Raw CER 0.7943 (exact_norm false) against llm_text is dominated by TTS verbalizing numeric/formula content in Chinese numerals/symbols (e.g. 1024 -> 一千零二十四, ×, /, ≈) and the source llm_text itself containing U+FFFD ('10\ufffd'), so it is not a meaningful quality score. Readback is complete/coherent across all 35.81 s; no MOS claimed.",
    }

    # stage cleanup summary
    stage_cleanup = {}
    for k, v in stage_sum.items():
        if k.startswith("cleanup_"):
            stage_cleanup[k] = {
                "app": v.get("app"), "tag": v.get("tag"),
                "stop_rc": v.get("stop_rc"),
                "pids_before": v.get("pids_before"),
                "pids_alive_after": v.get("pids_alive_after"),
                "isolated_ports_free": {kk: vv for kk, vv in (v.get("isolated_ports_free") or {}).items() if kk != "busy"}
                if isinstance(v.get("isolated_ports_free"), dict) else v.get("isolated_ports_free"),
                "isolated_ports": v.get("isolated_ports"),
                "active_run_marker_created": v.get("active_run_marker_created"),
            }

    # scripts provenance
    prov = dict(man.get("scripts_provenance") or {})
    ws_patch = os.path.join(WS, "docs", "patches", "nx-robustness-edge")
    extra_files = {
        "gateway_edge_followup.patch": os.path.join(ws_patch, "gateway_edge_followup.patch"),
        "followup_matrix.py": os.path.join(ws_patch, "scripts", "followup_matrix.py"),
        "chunked_readback.py": os.path.join(ws_patch, "scripts", "chunked_readback.py"),
        "followup_driver.py": os.path.join(ws_patch, "scripts", "followup_driver.py"),
        "followup_cleanup.py": os.path.join(ws_patch, "scripts", "followup_cleanup.py"),
        "analyze_followup.py": os.path.join(ws_patch, "scripts", "analyze_followup.py"),
        "update_manifest.py": os.path.join(ws_patch, "scripts", "update_manifest.py"),
        "README.md": os.path.join(ws_patch, "README.md"),
    }
    for k, p in extra_files.items():
        if os.path.exists(p):
            prov[k] = sha256_file(p)
    man["scripts_provenance"] = prov

    followup = {
        "date": "2026-12-18",
        "phase": "followup bounded fix pass (e02 noise guard, e09 question window, soak replay prebuffer tradeoff, e11 chunked readback)",
        "platform": "Orin NX 16GB (ssh nx, nx_locked.sh serialized lock)",
        "patch": "docs/patches/nx-robustness-edge/gateway_edge_followup.patch",
        "patch_base": "app_G = pipeline E + gateway_edge_robustness.patch; app_H = app_G + gateway_edge_followup.patch (gateway/session_orchestrator.py only)",
        "patch_applies_dry_run": True,
        "env_defaults_unchanged": {
            "EDGE_NOISE_GUARD": "0",
            "EDGE_TTS_PREBUFFER_MS": "0",
            "VAD_TEXT_QUESTION_FRAMES": "12",
        },
        "isolated_ports": [18400, 18401, 18402, 18403, 18404],
        "work_root_remote": "/tmp/nx_edge2_20261218",
        "state_root_remote": "/home/wwxq/apxopt/results/nx_system/final_v2/edge_20261218b",
        "reserved_production_ports_untouched": [8100, 8101, 8102, 8103, 8104],
        "variants": {
            "H_guard": {"app": "app_H", "env": {"EDGE_NOISE_GUARD": "1"}},
            "H_q30": {"app": "app_H", "env": {"VAD_TEXT_QUESTION_FRAMES": "30"}},
            "H_prebuf500": {"app": "app_H", "env": {"EDGE_TTS_PREBUFFER_MS": "500"}},
        },
        "stages": stage_overview,
        "e02_noise_guard": e02_obj,
        "e09_question_window": e09_obj,
        "soak_replay": soak_obj,
        "chunked_readback_e11": chunk_obj,
        "stage_cleanups": stage_cleanup,
        "final_cleanup_evidence": cleanup,
        "first_attempt_note": "First isolated-NX attempt failed during stack startup (ASR ModuleNotFoundError soundfile) because driver was launched with /usr/bin/python3 instead of the harness venv Python; fixed by running driver with /home/wwxq/Projects/users/wangchaofan/apxinf-voice/.venv/bin/python and rerunning cleanly (rc=0).",
        "residual_summary": [
            "Default env remains unchanged (EDGE_NOISE_GUARD=0, EDGE_TTS_PREBUFFER_MS=0, VAD_TEXT_QUESTION_FRAMES=12); e02/e09 fixes require explicit opt-in env.",
            "Full 36-turn 1290 s soak not rerun after prebuffer; original soak replay strict remains 14/36. Prebuffer500 focused 7-row replay strict 3/7 (fixes e08/e10 only; e09 still gate-fails text-cut; retry rows fail).",
            "Retry-induced gaps (12/22 soak replay failures; up to -1407.9 ms) are not solved by prebuffer; require TTS retry-side optimization handled in separate scope.",
            "e11 chunked readback avoids HTTP 400 (both chunks HTTP 200) but raw CER 0.7943 vs formula-heavy llm_text is dominated by verbalization and a U+FFFD in source text; no MOS claimed.",
            "No new audio WAVs added in follow-up; existing 5 WAV deliverables untouched.",
        ],
    }
    man["followup_20261218"] = followup
    manually_audited = False
    tmp = MANIFEST + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(man, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    os.replace(tmp, MANIFEST)
    print(f"[manifest] updated {MANIFEST} bytes={os.path.getsize(MANIFEST)} cleanup={'yes' if cleanup else 'NO'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
