#!/usr/bin/env python3
"""Compare follow-up isolated-NX stages and summarize evidence."""
from __future__ import annotations

import argparse
import json
import os
from typing import Any, Dict, List, Optional

LOG_KEYS = [
    "tts_retry", "tts_tail_cut", "q3_warning_no_eos", "q3_request_failed",
    "edge_guard", "edge_noise_guard", "gw_turn_end", "gw_asr_spec",
    "gw_ttfa", "gw_traceback", "asr_error", "gateway_lines",
]


def load(path: str) -> Optional[Dict[str, Any]]:
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def rec_of(row: Dict[str, Any]) -> Dict[str, Any]:
    return row.get("rec") or {}


def replay_strict(rec: Dict[str, Any]) -> bool:
    if (rec.get("replay_n_gaps") or 0) != 0:
        return False
    if (rec.get("replay_n_gaps_ge_50") or 0) != 0:
        return False
    m = rec.get("min_arrival_margin_ms")
    return m is None or float(m) >= 0.0


def clamp(x: Any, nd: int = 1) -> Any:
    if isinstance(x, (int, float)):
        return round(float(x), nd)
    return x


def delta(a: Any, b: Any, nd: int = 1) -> Optional[float]:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return round(float(b) - float(a), nd)
    return None


def row_view(row: Dict[str, Any], include_timeline: bool = False) -> Dict[str, Any]:
    rec = rec_of(row)
    ld = row.get("log_delta") or {}
    out: Dict[str, Any] = {
        "name": row.get("name"),
        "category": row.get("category"),
        "expected": row.get("expected"),
        "duration_s": row.get("duration_s"),
        "wall_s": row.get("wall_s"),
        "gate_pass": row.get("gate_pass"),
        "asr_cer": row.get("asr_cer"),
        "asr_exact_norm": row.get("asr_exact_norm"),
        "covers_both_questions": row.get("covers_both_questions"),
        "multi_asr_final": row.get("multi_asr_final"),
        "has_correction_marker": row.get("has_correction_marker"),
        "llm_nonempty": row.get("llm_nonempty"),
        "final_received": rec.get("final_received"),
        "no_turn": rec.get("no_turn"),
        "error": rec.get("error"),
        "unexpected_activity": rec.get("unexpected_activity"),
        "asr_text": rec.get("asr_text"),
        "asr_final_count": rec.get("asr_final_count"),
        "asr_final_texts": rec.get("asr_final_texts"),
        "trigger": rec.get("trigger"),
        "asr_ms": rec.get("asr_ms"),
        "llm_text": rec.get("llm_text"),
        "client_ttfa_ms": rec.get("client_ttfa_ms"),
        "ttfb_text_ms": rec.get("ttfb_text_ms"),
        "pcm_bytes": rec.get("pcm_bytes"),
        "pcm_audio_ms": rec.get("pcm_audio_ms"),
        "max_gap_ms": rec.get("max_gap_ms"),
        "max_underrun_ms": rec.get("max_underrun_ms"),
        "total_underrun_ms": rec.get("total_underrun_ms"),
        "clauses_seen": rec.get("clauses_seen"),
        "clause_audio_mismatch_ms": rec.get("clause_audio_mismatch_ms"),
        "barge_in_count": rec.get("barge_in_count"),
        "replay_n_gaps": rec.get("replay_n_gaps"),
        "replay_n_gaps_ge_50": rec.get("replay_n_gaps_ge_50"),
        "min_arrival_margin_ms": rec.get("min_arrival_margin_ms"),
        "n_clause_margins": rec.get("n_clause_margins"),
        "replay_strict_pass": replay_strict(rec),
        "turn_end_triggers": ld.get("turn_end_triggers"),
    }
    for k in LOG_KEYS:
        out["log_" + k] = ld.get(k)
    if include_timeline:
        out["clause_margins"] = rec.get("clause_margins")
        out["tts_clauses"] = rec.get("tts_clauses")
        out["timeline_analysis"] = analyze_timeline(rec)
    return out


def analyze_timeline(rec: Dict[str, Any]) -> Dict[str, Any]:
    timeline = rec.get("pcm_chunk_timeline") or []
    chunks = []
    for ch in timeline:
        if not isinstance(ch, dict):
            continue
        sr = int(ch.get("sr") or rec.get("first_sr") or 24000)
        nbytes = int(ch.get("bytes") or 0)
        chunks.append({"rel_ms": float(ch.get("rel_ms") or 0.0),
                       "n": max(0, nbytes // 2), "sr": sr})
    if not chunks:
        return {"n_chunks": 0}
    # clause ranges in samples
    sr0 = int(rec.get("first_sr") or 24000)
    clause_bounds: List[Dict[str, Any]] = []
    cur = 0
    for i, c in enumerate(rec.get("tts_clauses") or []):
        if not isinstance(c, dict):
            continue
        ams = c.get("audio_ms")
        if ams is None:
            continue
        csr = int(c.get("sample_rate") or sr0 or 24000)
        n = int(round(float(ams) * csr / 1000.0))
        clause_bounds.append({"clause": i, "start_sample": cur, "end_sample": cur + n,
                              "audio_ms": round(float(ams), 1),
                              "sample_rate": csr})
        cur += n
    # replay simulation (same as edge_probe.simulate_playback_from_probe)
    gaps = []
    play_end: Optional[float] = None
    sample_pos = 0
    first_arr = None
    last_end = None
    for idx, ch in enumerate(chunks):
        arr = ch["rel_ms"]
        dur = ch["n"] / max(1, ch["sr"]) * 1000.0
        if first_arr is None:
            first_arr = arr
        ch_start_s = sample_pos
        ch_end_s = sample_pos + ch["n"]
        sample_pos = ch_end_s
        if play_end is None:
            start = arr + 20.0
        elif play_end < arr:
            gap_ms = (arr + 20.0) - play_end
            clause_idx = None
            for cb in clause_bounds:
                if cb["start_sample"] <= ch_start_s < cb["end_sample"]:
                    clause_idx = cb["clause"]
                    break
            gaps.append({
                "gap_ms": round(gap_ms, 1),
                "chunk_idx": idx,
                "arrival_rel_ms": round(arr, 1),
                "prev_play_end_ms": round(play_end, 1),
                "cum_samples_before": ch_start_s,
                "clause_at_next_chunk": clause_idx,
            })
            start = arr + 20.0
        else:
            start = play_end
        end = start + dur
        play_end = end
        last_end = end
    # chunk arrival gaps (raw arrival-time differences > 50ms)
    arrival_gaps = []
    for i in range(1, len(chunks)):
        d = chunks[i]["rel_ms"] - chunks[i - 1]["rel_ms"]
        if d >= 50.0:
            arrival_gaps.append({"from_idx": i - 1, "to_idx": i,
                                 "prev_rel_ms": round(chunks[i - 1]["rel_ms"], 1),
                                 "next_rel_ms": round(chunks[i]["rel_ms"], 1),
                                 "delta_ms": round(d, 1),
                                 "bytes": chunks[i].get("bytes")})
    # max arrival delta
    arr_deltas = [chunks[i]["rel_ms"] - chunks[i - 1]["rel_ms"]
                  for i in range(1, len(chunks))]
    return {
        "n_chunks": len(chunks),
        "n_bytes": sum(c["n"] for c in chunks) * 2,
        "audio_ms_total": round(sum(c["n"] for c in chunks) / max(1, sr0) * 1000.0, 1),
        "first_rel_ms": round(first_arr or 0.0, 1),
        "last_play_end_rel_ms": round(last_end or 0.0, 1),
        "replay_gaps": gaps,
        "n_replay_gaps": len(gaps),
        "n_replay_gaps_ge_50": sum(1 for g in gaps if g["gap_ms"] >= 50.0),
        "max_replay_gap_ms": round(max([g["gap_ms"] for g in gaps] or [0.0]), 1),
        "max_arrival_delta_ms": round(max(arr_deltas or [0.0]), 1),
        "arrival_gaps_ge_50": arrival_gaps,
        "clause_bounds": clause_bounds,
        "clause_margins": rec.get("clause_margins"),
        "tts_clauses": rec.get("tts_clauses"),
    }


def by_name(stage: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    if not stage:
        return {}
    return {r["name"]: r for r in stage.get("rows") or []}


def stage_overview(stage: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not stage:
        return {"present": False}
    return {
        "present": True,
        "variant": stage.get("variant"),
        "n_wavs": stage.get("n_wavs"),
        "n_gate_pass": stage.get("n_gate_pass"),
        "n_error": stage.get("n_error"),
        "n_final_received": stage.get("n_final_received"),
        "n_no_turn": stage.get("n_no_turn"),
        "n_replay_strict_pass": sum(1 for r in stage.get("rows") or []
                                    if replay_strict(rec_of(r))),
        "elapsed_s": stage.get("elapsed_s"),
        "metrics": stage.get("metrics"),
        "log_delta_totals": stage.get("log_delta_totals"),
    }


def compare(base: Dict[str, Dict[str, Any]], other: Dict[str, Dict[str, Any]],
            names: List[str], timeline: bool = False) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    ttfa_deltas = []
    for n in names:
        if n not in base or n not in other:
            continue
        b, o = base[n], other[n]
        br, orr = rec_of(b), rec_of(o)
        item = {
            "base": row_view(b, include_timeline=timeline),
            "post": row_view(o, include_timeline=timeline),
            "delta": {
                "gate_pass_changed": bool(b.get("gate_pass")) != bool(o.get("gate_pass")),
                "client_ttfa_ms": delta(br.get("client_ttfa_ms"), orr.get("client_ttfa_ms")),
                "ttfb_text_ms": delta(br.get("ttfb_text_ms"), orr.get("ttfb_text_ms")),
                "max_gap_ms": delta(br.get("max_gap_ms"), orr.get("max_gap_ms")),
                "max_underrun_ms": delta(br.get("max_underrun_ms"), orr.get("max_underrun_ms")),
                "min_arrival_margin_ms": delta(br.get("min_arrival_margin_ms"),
                                               orr.get("min_arrival_margin_ms")),
                "replay_n_gaps": delta(br.get("replay_n_gaps"), orr.get("replay_n_gaps"), 0),
                "replay_n_gaps_ge_50": delta(br.get("replay_n_gaps_ge_50"),
                                             orr.get("replay_n_gaps_ge_50"), 0),
                "clause_audio_mismatch_ms": delta(br.get("clause_audio_mismatch_ms"),
                                                  orr.get("clause_audio_mismatch_ms")),
                "pcm_bytes": delta(br.get("pcm_bytes"), orr.get("pcm_bytes"), 0),
                "llm_text_same": (br.get("llm_text") or "") == (orr.get("llm_text") or ""),
                "asr_text_same": (br.get("asr_text") or "") == (orr.get("asr_text") or ""),
            },
        }
        if isinstance(item["delta"]["client_ttfa_ms"], (int, float)):
            ttfa_deltas.append(item["delta"]["client_ttfa_ms"])
        out[n] = item
    ttfa_deltas_sorted = sorted(ttfa_deltas)
    summary = {
        "n_common": len(out),
        "n_ttfa_delta": len(ttfa_deltas_sorted),
        "ttfa_delta_ms": {
            "min": ttfa_deltas_sorted[0] if ttfa_deltas_sorted else None,
            "p50": ttfa_deltas_sorted[len(ttfa_deltas_sorted) // 2] if ttfa_deltas_sorted else None,
            "max": ttfa_deltas_sorted[-1] if ttfa_deltas_sorted else None,
            "mean": round(sum(ttfa_deltas_sorted) / len(ttfa_deltas_sorted), 1)
            if ttfa_deltas_sorted else None,
        },
        "rows": out,
    }
    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--results-dir", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    d = args.results_dir
    base_s = load(os.path.join(d, "edge2_E_baseline.json"))
    guard_s = load(os.path.join(d, "edge2_H_guard.json"))
    q30_s = load(os.path.join(d, "edge2_H_q30.json"))
    pre_s = load(os.path.join(d, "edge2_H_prebuf500.json"))
    chunk_s = load(os.path.join(d, "chunked_readback_e11.json"))
    stage_sum_s = load(os.path.join(d, "followup_stage_summary.json"))

    base, guard, q30, pre = by_name(base_s), by_name(guard_s), by_name(q30_s), by_name(pre_s)
    out: Dict[str, Any] = {
        "sources": {
            "baseline": os.path.join(d, "edge2_E_baseline.json"),
            "guard": os.path.join(d, "edge2_H_guard.json"),
            "q30": os.path.join(d, "edge2_H_q30.json"),
            "prebuf500": os.path.join(d, "edge2_H_prebuf500.json"),
            "chunked_readback": os.path.join(d, "chunked_readback_e11.json"),
        },
        "stages": {
            "E_baseline": stage_overview(base_s),
            "H_guard": stage_overview(guard_s),
            "H_q30": stage_overview(q30_s),
            "H_prebuf500": stage_overview(pre_s),
        },
    }
    if base and guard:
        common_guard = [n for n in base if n in guard]
        out["guard_comparison"] = compare(base, guard, common_guard)
    if base and q30:
        common_q30 = [n for n in base if n in q30]
        out["q30_comparison"] = compare(base, q30, common_q30)
    if base and pre:
        common_pre = [n for n in base if n in pre]
        out["prebuf500_comparison"] = compare(base, pre, common_pre, timeline=True)
    if chunk_s:
        rows = []
        for r in chunk_s.get("rows") or []:
            chunks = r.get("chunks") or []
            rows.append({
                "label": r.get("label"),
                "duration_s": r.get("duration_s"),
                "chunk_seconds": r.get("chunk_seconds"),
                "n_chunks": r.get("n_chunks"),
                "chunks": [{"idx": c.get("idx"), "start_s": c.get("start_s"),
                            "end_s": c.get("end_s"), "duration_s": c.get("duration_s"),
                            "text": c.get("text"), "error": c.get("error"),
                            "http_ms": c.get("http_ms")} for c in chunks],
                "text": r.get("text"),
                "expected_text": r.get("expected_text"),
                "cer": r.get("cer"),
                "exact_norm": r.get("exact_norm"),
            })
        out["chunked_readback"] = {"asr_url": chunk_s.get("asr_url"),
                                   "chunk_seconds": chunk_s.get("chunk_seconds"),
                                   "rows": rows}
    if stage_sum_s:
        out["stage_run_summary"] = stage_sum_s
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    print(f"[analyze] wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
