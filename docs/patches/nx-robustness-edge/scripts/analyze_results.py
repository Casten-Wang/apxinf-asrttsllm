#!/usr/bin/env python3
"""Aggregate edge/protocol/soak/audio results into compact tables + report JSON."""
from __future__ import annotations

import glob
import json
import math
import os
import statistics
import sys
from typing import Any, Dict, List, Optional

PUNCT = __import__("re").compile(r"[\s，。！？、；：,.!?;:\"'“”‘’（）()《》<>—\-~·…]+")


def norm(s: str) -> str:
    return PUNCT.sub("", (s or "")).lower()


def pcts(vals: List[float]) -> Dict[str, float]:
    vals = sorted(float(v) for v in vals if v is not None)
    if not vals:
        return {}
    def q(p):
        return vals[min(len(vals) - 1, int(round(p * (len(vals) - 1))))]
    return {"n": len(vals), "min": round(vals[0], 1), "p50": round(statistics.median(vals), 1),
            "p90": round(q(0.9), 1), "p99": round(q(0.99), 1), "max": round(vals[-1], 1),
            "mean": round(sum(vals) / len(vals), 1)}


def edge_gate(exp: str, rec: Dict[str, Any], multi_asr: bool = False) -> bool:
    err = rec.get("error")
    if exp == "one_turn":
        return bool(rec.get("final_received") and rec.get("llm_text") and (rec.get("pcm_bytes") or 0) > 0
                    and not err and rec.get("first_sr") in (None, 24000)
                    and abs(rec.get("clause_audio_mismatch_ms") or 0.0) <= 50.0
                    and (rec.get("barge_in_count") or 0) == 0 and not multi_asr)
    if exp == "one_turn_capped":
        return bool(rec.get("final_received") and rec.get("llm_text") and (rec.get("pcm_bytes") or 0) > 0 and not err)
    if exp in ("no_turn", "no_turn_or_blip"):
        activity = bool(rec.get("final_received") or (rec.get("pcm_bytes") or 0) > 0
                        or (rec.get("asr_final_count") or 0) > 0 or (rec.get("delta_count") or 0) > 0)
        return bool(not activity and not err)
    if exp == "one_turn_capped":
        return bool(not err)
    return bool(not err)


def summarize_edge(path: str) -> Dict[str, Any]:
    j = json.load(open(path, encoding="utf-8"))
    rows = j.get("rows", [])
    out_rows = []
    for r in rows:
        rec = r.get("rec") or {}
        exp = r.get("expected")
        multi = bool((rec.get("asr_final_count") or 0) > 1)
        gate = edge_gate(exp, rec, multi_asr=(multi and exp == "one_turn"))
        row = {
            "name": r.get("name"), "category": r.get("category"), "expected": exp,
            "duration_s": r.get("duration_s"), "input_format": r.get("input_format"),
            "final_received": rec.get("final_received"), "no_turn": rec.get("no_turn"),
            "error": rec.get("error"), "asr_text": rec.get("asr_text"),
            "asr_final_count": rec.get("asr_final_count"),
            "asr_final_texts": rec.get("asr_final_texts"),
            "llm_text": rec.get("llm_text"),
            "trigger": rec.get("trigger"),
            "client_ttfa_ms": rec.get("client_ttfa_ms"),
            "ttfb_text_ms": rec.get("ttfb_text_ms"),
            "max_gap_ms": rec.get("max_gap_ms"),
            "max_underrun_ms": rec.get("max_underrun_ms"),
            "total_underrun_ms": rec.get("total_underrun_ms"),
            "pcm_audio_ms": rec.get("pcm_audio_ms"),
            "clauses_seen": rec.get("clauses_seen"),
            "clause_audio_mismatch_ms": rec.get("clause_audio_mismatch_ms"),
            "replay_n_gaps": rec.get("replay_n_gaps"),
            "replay_n_gaps_ge_50": rec.get("replay_n_gaps_ge_50"),
            "min_arrival_margin_ms": rec.get("min_arrival_margin_ms"),
            "barge_in_count": rec.get("barge_in_count"),
            "barge_in_reasons": rec.get("barge_in_reasons"),
            "asr_cer": r.get("asr_cer"),
            "asr_exact_norm": r.get("asr_exact_norm"),
            "covers_both_questions": r.get("covers_both_questions"),
            "has_correction_marker": r.get("has_correction_marker"),
            "multi_asr_final": multi,
            "log_delta": r.get("log_delta"),
            "gate_pass": gate,
            "wall_s": r.get("wall_s"),
        }
        out_rows.append(row)
    def vals(k):
        return [r[k] for r in out_rows if isinstance(r.get(k), (int, float))]
    trig_dist: Dict[str, int] = {}
    for r in out_rows:
        t = r.get("trigger")
        if t:
            base = str(t).split("(")[0]
            trig_dist[base] = trig_dist.get(base, 0) + 1
    retries = sum((r.get("log_delta") or {}).get("tts_retry", 0) for r in out_rows)
    tail_cuts = sum((r.get("log_delta") or {}).get("tts_tail_cut", 0) for r in out_rows)
    q3warn = sum((r.get("log_delta") or {}).get("q3_warning_no_eos", 0) for r in out_rows)
    agg = {
        "variant": j.get("variant"), "n": len(out_rows),
        "elapsed_s": j.get("elapsed_s"),
        "n_gate_pass_recomputed": sum(1 for r in out_rows if r["gate_pass"]),
        "n_error": sum(1 for r in out_rows if r["error"]),
        "n_final_received": sum(1 for r in out_rows if r["final_received"]),
        "client_ttfa_ms": pcts(vals("client_ttfa_ms")),
        "ttfb_text_ms": pcts(vals("ttfb_text_ms")),
        "max_gap_ms": pcts(vals("max_gap_ms")),
        "max_underrun_ms": pcts(vals("max_underrun_ms")),
        "total_underrun_ms": pcts(vals("total_underrun_ms")),
        "clause_audio_mismatch_ms": pcts(vals("clause_audio_mismatch_ms")),
        "min_arrival_margin_ms": pcts(vals("min_arrival_margin_ms")),
        "asr_cer": pcts(vals("asr_cer")),
        "trigger_dist": trig_dist,
        "tts_retry_total": retries, "tts_tail_cut_total": tail_cuts,
        "q3_warning_no_eos_total": q3warn,
        "n_retry_turns": sum(1 for r in out_rows if (r.get("log_delta") or {}).get("tts_retry", 0) > 0),
    }
    return {"meta": {k: v for k, v in j.items() if k not in ("rows", "scenarios")},
            "agg": agg, "rows": out_rows, "scenarios": j.get("scenarios")}


def summarize_protocol(path: str) -> Dict[str, Any]:
    j = json.load(open(path, encoding="utf-8"))
    tests = []
    for t in j.get("tests", []):
        row = {k: t.get(k) for k in (
            "name", "raw", "bad_text", "pass", "pass_with_guard", "alive_same_conn",
            "final_received", "error", "closed_code", "recovery_ok_after_reconnect",
            "exception", "idle_s", "alive_before_turn", "client_ttfa_ms", "asr_text",
            "send_ms", "server_recovered", "got_first_pcm_before_disconnect",
            "elapsed_s", "n", "open_fail_count",
        ) if k in t}
        if t.get("rec"):
            row["rec_detail"] = {k: t["rec"].get(k) for k in (
                "final_received", "no_turn", "error", "asr_text", "llm_text",
                "asr_final_count", "trigger", "client_ttfa_ms", "pcm_bytes",
                "barge_in_count", "max_gap_ms", "clause_audio_mismatch_ms") if k in t["rec"]}
        if t.get("recovery"):
            row["recovery_ok"] = t["recovery"].get("ok")
            row["recovery_error"] = t["recovery"].get("error")
            row["recovery_ttfa"] = t["recovery"].get("client_ttfa_ms")
        if t.get("rows"):
            row["rows"] = t["rows"]
        tests.append(row)
    before = j.get("stats_before") or {}
    after = j.get("stats_after") or {}
    deltas = {}
    for name in ("gateway", "asr", "tts", "llm"):
        b, a = before.get(name) or {}, after.get(name) or {}
        deltas[name] = {
            "rss_before_kb": b.get("rss_kb"), "rss_after_kb": a.get("rss_kb"),
            "rss_delta_kb": (a.get("rss_kb") - b.get("rss_kb")) if b.get("rss_kb") and a.get("rss_kb") else None,
            "fds_before": b.get("fds"), "fds_after": a.get("fds"),
            "fds_delta": (a.get("fds") - b.get("fds")) if b.get("fds") is not None and a.get("fds") is not None else None,
            "threads_before": b.get("threads"), "threads_after": a.get("threads"),
            "threads_delta": (a.get("threads") - b.get("threads")) if b.get("threads") is not None and a.get("threads") is not None else None,
        }
    return {
        "ws": j.get("ws"), "n_tests": j.get("n_tests"), "n_pass": j.get("n_pass"),
        "n_pass_with_guard": j.get("n_pass_with_guard"),
        "n_alive_same_conn": j.get("n_alive_same_conn"), "n_exceptions": j.get("n_exceptions"),
        "log_push": j.get("log_push"), "health_after": j.get("health_after"),
        "deltas": deltas, "tests": tests,
    }


def main() -> int:
    base = sys.argv[1] if len(sys.argv) > 1 else "/tmp/nx_edge_20261218/results"
    out: Dict[str, Any] = {"base": base}
    def load(p):
        return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else None
    paths = {
        "edge_A": os.path.join(base, "part1", "edge_A.json"),
        "edge_E": os.path.join(base, "part1", "edge_E.json"),
        "edge_G": os.path.join(base, "part1", "edge_G_subset.json"),
        "proto_pre": os.path.join(base, "part1", "protocol_pre_E.json"),
        "proto_post": os.path.join(base, "part1", "protocol_post_G.json"),
        "soak": os.path.join(base, "soak", "soak_E.json"),
        "audio": os.path.join(base, "soak", "audio_analysis.json"),
    }
    for k in ("edge_A", "edge_E", "edge_G"):
        if os.path.exists(paths[k]):
            out[k] = summarize_edge(paths[k])
    for k in ("proto_pre", "proto_post"):
        if os.path.exists(paths[k]):
            out[k] = summarize_protocol(paths[k])
    if os.path.exists(paths["soak"]):
        s = load(paths["soak"])
        out["soak"] = {
            "variant": s.get("variant"), "n_turns": s.get("n_turns"),
            "elapsed_s": s.get("elapsed_s"), "target_seconds": s.get("target_seconds"),
            "n_gate_pass": s.get("n_gate_pass"), "n_gate_fail": s.get("n_gate_fail"),
            "gate_fail_indices": s.get("gate_fail_indices"),
            "n_replay_strict_pass": s.get("n_replay_strict_pass"),
            "n_replay_strict_fail": s.get("n_replay_strict_fail"),
            "replay_fail_indices": s.get("replay_fail_indices"),
            "metrics": s.get("metrics"), "asr_exact_norm_rate": s.get("asr_exact_norm_rate"),
            "log_totals": s.get("log_totals"), "sysmon": s.get("sysmon"),
            "health_end": s.get("health_end"),
            "drift_first_vs_last_third": s.get("drift_first_vs_last_third"),
            "turn_durations_s": s.get("turn_durations_s"),
            "turns": [{k: t.get(k) for k in ("i", "name", "category", "wall_s", "asr_cer",
                                              "asr_exact_norm", "gate_pass", "replay_strict_ok",
                                              "saved_pcm")} for t in s.get("turns", [])],
        }
    if os.path.exists(paths["audio"]):
        a = load(paths["audio"])
        out["audio"] = a
    os.makedirs(os.path.join(base, "analysis"), exist_ok=True)
    with open(os.path.join(base, "analysis", "summary.json"), "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    print("wrote", os.path.join(base, "analysis", "summary.json"))
    if "edge_A" in out and "edge_E" in out:
        for k in ("edge_A", "edge_E", "edge_G"):
            if k in out:
                print(k, json.dumps(out[k]["agg"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
