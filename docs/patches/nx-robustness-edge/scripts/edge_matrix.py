#!/usr/bin/env python3
"""Edge-input matrix runner on the isolated NX stack."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import websockets

from edge_probe import load_pcm, pcts, probe_turn

FORBIDDEN_PORTS = {8100, 8101, 8102, 8103, 8104}
_PUNCT_RE = re.compile(r"[\s，。！？、；：,.!?;:\"'“”‘’（）()《》<>—\-~·…]+")


def norm_text(s: str) -> str:
    return _PUNCT_RE.sub("", (s or "")).lower()


def edit_distance(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
        prev = cur
    return prev[-1]


def cer(hyp: str, ref: Optional[str]) -> Optional[float]:
    if not ref:
        return None
    r, h = norm_text(ref), norm_text(hyp)
    if not r:
        return None
    return round(edit_distance(r, h) / len(r), 4)


def exact_norm(hyp: str, ref: Optional[str]) -> Optional[bool]:
    if ref is None:
        return None
    return norm_text(hyp) == norm_text(ref)


class LogTracker:
    PATTERNS = {
        "tts_retry": "[gw-tts] retry",
        "tts_tail_cut": "[gw-tts] tail-cut",
        "q3_warning_no_eos": "[q3tts] WARNING no EOS",
        "q3_request_failed": "[q3tts] request failed",
        "edge_guard": "edge_ws_guard",
        "gw_traceback": "Traceback",
        "asr_error": "[asr] error",
    }

    def __init__(self, log_dir: str):
        self.log_dir = log_dir
        self.offsets: Dict[str, int] = {}
        self.files = {"gateway": "gateway.log", "tts": "tts.log", "asr": "asr.log"}

    def _read_new(self, name: str) -> str:
        path = os.path.join(self.log_dir, self.files[name])
        if not os.path.exists(path):
            return ""
        off = self.offsets.get(name, 0)
        try:
            size = os.path.getsize(path)
            if size < off:
                off = 0
            with open(path, "rb") as fh:
                fh.seek(off)
                data = fh.read()
                self.offsets[name] = off + len(data)
            return data.decode("utf-8", "replace")
        except Exception:
            return ""

    def snapshot(self, key: str = "total") -> Dict[str, int]:
        text = self._read_new("gateway") + "\n" + self._read_new("tts") + "\n" + self._read_new("asr")
        out = {k: text.count(v) for k, v in self.PATTERNS.items()}
        triggers: Dict[str, int] = {}
        for m in re.finditer(r"trigger=([A-Za-z0-9_()=.\-]+)", text):
            trig = m.group(1).split("(")[0]
            triggers[trig] = triggers.get(trig, 0) + 1
        out["turn_end_triggers"] = triggers
        out["gateway_lines"] = text.count("\n")
        return out


def diff_snap(before: Dict[str, Any], after: Dict[str, Any]) -> Dict[str, Any]:
    d: Dict[str, Any] = {}
    for k in before:
        if k == "turn_end_triggers":
            tr = {}
            for tk in set(before[k]) | set(after[k]):
                v = after[k].get(tk, 0) - before[k].get(tk, 0)
                if v:
                    tr[tk] = v
            d[k] = tr
        else:
            d[k] = after.get(k, 0) - before.get(k, 0)
    return d


async def open_ws(ws_url: str):
    ws = await websockets.connect(ws_url, max_size=64 * 1024 * 1024, open_timeout=15.0,
                                  ping_interval=None)
    deadline = time.time() + 15.0
    while time.time() < deadline:
        msg = await asyncio.wait_for(ws.recv(), timeout=15.0)
        if isinstance(msg, str):
            try:
                d = json.loads(msg)
            except Exception:
                continue
            if d.get("type") == "ready":
                return ws, d
    raise RuntimeError("no ready message")


def compact_rec(rec: Dict[str, Any]) -> Dict[str, Any]:
    keys = [
        "label", "final_received", "no_turn", "unexpected_activity", "error",
        "asr_text", "asr_final_count", "asr_final_texts", "trigger", "asr_ms",
        "llm_text", "llm_deltas_match_text", "delta_count", "llm_delta1_2_gap_ms",
        "llm_delta_max_gap_ms", "client_ttfa_ms", "ttfb_text_ms", "ttfb_llm_delta_ms",
        "first_pcm_after_eos_ms", "pcm_bytes", "pcm_chunks", "first_sr", "pcm_audio_ms",
        "max_gap_ms", "max_underrun_ms", "total_underrun_ms", "clauses_seen",
        "clauses_audio_ms_sum", "clause_audio_mismatch_ms", "tts_clauses",
        "replay_n_gaps", "replay_n_gaps_ge_50", "replay_n_items_with_gaps",
        "min_arrival_margin_ms", "n_clause_margins", "barge_in_count",
        "barge_in_reasons", "state_seq", "turn_rtf", "msg_type_counts",
        "asr_wait_ms", "first_clause_ready_ms", "tts_first_ms", "t_final_rel",
    ]
    out = {k: rec[k] for k in keys if k in rec}
    out["pcm_sha256"] = rec.get("pcm_sha256")
    out["llm_text_sha256"] = rec.get("llm_text_sha256")
    out["asr_text_sha256"] = rec.get("asr_text_sha256")
    return out


async def run_one(ws_url: str, wav_path: str, meta: Dict[str, Any], log_tracker: LogTracker,
                  pcm_dir: Optional[str], save_pcm: bool,
                  trailing_ms: float = 1500.0, explicit_eos: bool = False,
                  expect_turn: Optional[bool] = None, timeout: float = 120.0,
                  quiet_timeout: float = 2.2, label: str = "") -> Dict[str, Any]:
    name = meta["name"]
    exp = meta.get("expected", "one_turn")
    if expect_turn is None:
        expect_turn = exp not in ("no_turn", "no_turn_or_blip", "turn_or_blip", "no_turn_or_turn")
    pcm, fmt = load_pcm(wav_path)
    ws, ready = await open_ws(ws_url)
    log_before = log_tracker.snapshot()
    t0 = time.time()
    try:
        rec = await probe_turn(
            ws, pcm, chunk_samples=512, trailing_silence_ms=trailing_ms,
            explicit_eos=explicit_eos, timeout=timeout, quiet_timeout=quiet_timeout,
            expect_turn=expect_turn, save_pcm=save_pcm, label=label or name,
        )
    except Exception as exc:
        rec = {"label": label or name, "error": f"probe_exc:{exc!r}", "final_received": False,
               "llm_text": "", "asr_text": ""}
    finally:
        try:
            await ws.close()
        except Exception:
            pass
    wall_s = round(time.time() - t0, 2)
    log_delta = diff_snap(log_before, log_tracker.snapshot())
    out: Dict[str, Any] = {
        "name": name,
        "category": meta.get("category"),
        "expected": exp,
        "duration_s": meta.get("duration_s"),
        "reference": meta.get("reference"),
        "input_format": fmt,
        "expect_turn": expect_turn,
        "wall_s": wall_s,
        "log_delta": log_delta,
        "rec": compact_rec(rec),
    }
    out["asr_cer"] = cer(rec.get("asr_text") or "", meta.get("reference"))
    out["asr_exact_norm"] = exact_norm(rec.get("asr_text") or "", meta.get("reference"))
    # quality/coverage booleans for special categories
    asr_n = norm_text(rec.get("asr_text") or "")
    llm_n = norm_text(rec.get("llm_text") or "")
    if meta.get("category") == "two_questions":
        out["covers_both_questions"] = bool(("今天" in asr_n or "天气" in asr_n) and ("明天" in asr_n))
        out["multi_asr_final"] = bool((rec.get("asr_final_count") or 0) > 1)
    if meta.get("category") == "self_correction":
        out["has_correction_marker"] = ("不是" in asr_n and ("北京" in asr_n or "后天" in asr_n))
    if meta.get("category") == "clipping":
        out["llm_nonempty"] = bool(llm_n)
    if save_pcm and pcm_dir and rec.get("_pcm_bytes_store"):
        os.makedirs(pcm_dir, exist_ok=True)
        ppath = os.path.join(pcm_dir, f"{name}.pcm")
        with open(ppath, "wb") as fh:
            fh.write(rec["_pcm_bytes_store"])
        out["saved_pcm"] = ppath
    rec.pop("_pcm_bytes_store", None)
    # gate evaluation per expectation
    err = rec.get("error")
    if exp == "one_turn":
        out["gate_pass"] = bool(rec.get("final_received") and rec.get("llm_text") and
                                (rec.get("pcm_bytes") or 0) > 0 and not err and
                                (rec.get("first_sr") in (None, 24000)) and
                                abs(rec.get("clause_audio_mismatch_ms") or 0.0) <= 50.0 and
                                (rec.get("barge_in_count") or 0) == 0 and
                                not out.get("multi_asr_final", False))
    elif exp == "one_turn_capped":
        out["gate_pass"] = bool(rec.get("final_received") and rec.get("llm_text") and
                                (rec.get("pcm_bytes") or 0) > 0 and not err)
    elif exp in ("no_turn", "no_turn_or_blip"):
        activity = bool(rec.get("final_received") or (rec.get("pcm_bytes") or 0) > 0 or
                        (rec.get("asr_final_count") or 0) > 0 or (rec.get("delta_count") or 0) > 0)
        out["unexpected_response_activity"] = activity
        out["gate_pass"] = bool(not activity and not err)
        if rec.get("final_received"):
            out["accept_with_response"] = True
    else:  # optional turn
        out["gate_pass"] = bool(not err)
    return out


async def run_rapid_scenario(ws_url: str, wavs: List[Dict[str, Any]], wav_dir: str,
                             log_tracker: LogTracker, pcm_dir: Optional[str]) -> Dict[str, Any]:
    ws, _ = await open_ws(ws_url)
    turns = []
    log_before = log_tracker.snapshot()
    try:
        for i, meta in enumerate(wavs):
            pcm, fmt = load_pcm(os.path.join(wav_dir, meta["file"]))
            rec = await probe_turn(ws, pcm, trailing_silence_ms=800.0, explicit_eos=True,
                                   timeout=60.0, expect_turn=True, label=f"rapid_{i}")
            rec.pop("_pcm_bytes_store", None)
            turns.append({
                "i": i, "name": meta["name"], "rec": compact_rec(rec),
                "asr_cer": cer(rec.get("asr_text") or "", meta.get("reference")),
            })
            await asyncio.sleep(0.15)
    except Exception as exc:
        turns.append({"error": f"rapid_exc:{exc!r}"})
    finally:
        try:
            await ws.close()
        except Exception:
            pass
    log_delta = diff_snap(log_before, log_tracker.snapshot())
    ok = len(turns) == len(wavs) and all(
        t.get("rec", {}).get("final_received") and not t.get("rec", {}).get("error") for t in turns
    )
    return {"name": "scenario_rapid_short_turns_same_conn", "turns": turns,
            "log_delta": log_delta, "gate_pass": bool(ok)}


def select_subset(manifest: Dict[str, Any], names: List[str]) -> List[Dict[str, Any]]:
    if not names:
        return list(manifest["wavs"])
    wanted = set(names)
    return [w for w in manifest["wavs"] if w["name"] in wanted]


async def main_async(args: argparse.Namespace) -> int:
    with open(args.manifest, "r", encoding="utf-8") as fh:
        manifest = json.load(fh)
    metas = select_subset(manifest, [x for x in (args.only or "").split(",") if x])
    log_tracker = LogTracker(args.log_dir)
    # prime offsets so per-turn deltas only cover this run
    _ = log_tracker.snapshot("init")
    rows: List[Dict[str, Any]] = []
    t_all0 = time.time()
    for meta in metas:
        wav_path = os.path.join(args.wav_dir, meta["file"])
        exp = meta.get("expected", "one_turn")
        is_long = meta.get("category") == "ultra_long"
        save = bool(args.save_pcm_names and meta["name"] in set(args.save_pcm_names.split(",")))
        if exp in ("no_turn", "no_turn_or_blip", "turn_or_blip", "no_turn_or_turn"):
            row = await run_one(ws_url=args.ws, wav_path=wav_path, meta=meta,
                                log_tracker=log_tracker, pcm_dir=args.save_pcm_dir,
                                save_pcm=save, trailing_ms=800.0, explicit_eos=True,
                                expect_turn=False, timeout=60.0, quiet_timeout=2.2)
        else:
            row = await run_one(ws_url=args.ws, wav_path=wav_path, meta=meta,
                                log_tracker=log_tracker, pcm_dir=args.save_pcm_dir,
                                save_pcm=save, trailing_ms=1500.0, explicit_eos=False,
                                expect_turn=True, timeout=150.0 if is_long else 100.0)
        rows.append(row)
        print(f"[edge] {args.variant} {row['name']:34s} pass={row.get('gate_pass')} "
              f"wall={row['wall_s']}s err={row['rec'].get('error')} "
              f"ttfa={row['rec'].get('client_ttfa_ms')} asr={row['rec'].get('asr_text')!r} "
              f"ttfa_trigger={row['log_delta'].get('turn_end_triggers')}", flush=True)
    scenarios = []
    if not args.no_scenarios:
        rapid_names = ["e07_rapid_1_open_light", "e07_rapid_2_time_q",
                       "e07_rapid_3_play_music", "e07_rapid_4_math_q"]
        by_name = {w["name"]: w for w in manifest["wavs"]}
        rapid_metas = [by_name[n] for n in rapid_names if n in by_name]
        if all(n in by_name for n in rapid_names) and set(rapid_names).issubset({m["name"] for m in metas}):
            sc = await run_rapid_scenario(args.ws, rapid_metas, args.wav_dir, log_tracker, args.save_pcm_dir)
            scenarios.append(sc)
            print(f"[edge] {args.variant} rapid scenario pass={sc.get('gate_pass')}", flush=True)
    elapsed = round(time.time() - t_all0, 2)
    # aggregate
    def vals(key):
        return [float(r["rec"][key]) for r in rows if isinstance(r["rec"].get(key), (int, float))]
    summary = {
        "variant": args.variant,
        "ws": args.ws,
        "n_wavs": len(rows),
        "elapsed_s": elapsed,
        "n_gate_pass": sum(1 for r in rows if r.get("gate_pass")),
        "n_error": sum(1 for r in rows if r["rec"].get("error")),
        "n_final_received": sum(1 for r in rows if r["rec"].get("final_received")),
        "n_no_turn": sum(1 for r in rows if r["rec"].get("no_turn")),
        "metrics": {
            "client_ttfa_ms": pcts(vals("client_ttfa_ms")),
            "ttfb_text_ms": pcts(vals("ttfb_text_ms")),
            "max_gap_ms": pcts(vals("max_gap_ms")),
            "max_underrun_ms": pcts(vals("max_underrun_ms")),
            "clause_audio_mismatch_ms": pcts(vals("clause_audio_mismatch_ms")),
            "min_arrival_margin_ms": pcts(vals("min_arrival_margin_ms")),
        },
        "log_delta_totals": diff_snap(
            {k: 0 if k != "turn_end_triggers" else {} for k in ["tts_retry", "tts_tail_cut",
             "q3_warning_no_eos", "q3_request_failed", "edge_guard", "gw_traceback",
             "asr_error", "turn_end_triggers", "gateway_lines"]},
            {
                "tts_retry": sum(r["log_delta"].get("tts_retry", 0) for r in rows),
                "tts_tail_cut": sum(r["log_delta"].get("tts_tail_cut", 0) for r in rows),
                "q3_warning_no_eos": sum(r["log_delta"].get("q3_warning_no_eos", 0) for r in rows),
                "q3_request_failed": sum(r["log_delta"].get("q3_request_failed", 0) for r in rows),
                "edge_guard": sum(r["log_delta"].get("edge_guard", 0) for r in rows),
                "gw_traceback": sum(r["log_delta"].get("gw_traceback", 0) for r in rows),
                "asr_error": sum(r["log_delta"].get("asr_error", 0) for r in rows),
                "turn_end_triggers": {},
                "gateway_lines": sum(r["log_delta"].get("gateway_lines", 0) for r in rows),
            },
        ),
        "rows": rows,
        "scenarios": scenarios,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
    print(f"[edge] wrote {args.out} n={len(rows)} pass={summary['n_gate_pass']} elapsed={elapsed}s", flush=True)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ws", default="ws://127.0.0.1:18400/ws/voice")
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--wav-dir", required=True)
    ap.add_argument("--log-dir", required=True)
    ap.add_argument("--run-dir", default="")
    ap.add_argument("--variant", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", default="")
    ap.add_argument("--save-pcm-dir", default="")
    ap.add_argument("--save-pcm-names", default="")
    ap.add_argument("--no-scenarios", action="store_true")
    args = ap.parse_args()
    parsed = urlparse(args.ws)
    if parsed.port in FORBIDDEN_PORTS:
        print("REFUSING production port", parsed.port)
        return 2
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
