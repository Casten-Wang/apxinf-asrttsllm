#!/usr/bin/env python3
"""Long-soak sequential mixed workload + system monitor on the isolated NX stack."""
from __future__ import annotations

import argparse
import asyncio
import glob
import json
import os
import time
from typing import Any, Dict, List, Optional

import websockets

from edge_probe import load_pcm, pcts, probe_turn
from edge_matrix import LogTracker, compact_rec, diff_snap, cer, exact_norm, norm_text, open_ws
from protocol_tests import stack_stats, health_ok

FORBIDDEN_PORTS = {8100, 8101, 8102, 8103, 8104}


def read_sysfs(paths: List[str]) -> Optional[str]:
    for p in paths:
        try:
            with open(p) as fh:
                return fh.read().strip()
        except Exception:
            continue
    return None


def sample_sys(run_dir: str) -> Dict[str, Any]:
    st = stack_stats(run_dir)
    out: Dict[str, Any] = {
        "t": round(time.time(), 3),
        "meminfo": st.get("meminfo", {}),
        "procs": {},
        "temps_mC": {
            "gpu": read_sysfs([
                "/sys/devices/virtual/thermal/thermal_zone1/temp",
                "/sys/class/thermal/thermal_zone1/temp",
            ]),
            "cpu": read_sysfs([
                "/sys/devices/virtual/thermal/thermal_zone2/temp",
                "/sys/class/thermal/thermal_zone2/temp",
            ]),
        },
        "gpu_freq_hz": None,
        "cpu_freq_khz": read_sysfs([
            "/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq",
            "/sys/devices/system/cpu/cpu4/cpufreq/scaling_cur_freq",
        ]),
        "loadavg": None,
    }
    for name in ("gateway", "asr", "tts", "llm"):
        p = st.get(name, {})
        out["procs"][name] = {
            "pid": p.get("pid"),
            "alive": p.get("alive"),
            "rss_kb": p.get("rss_kb"),
            "threads": p.get("threads"),
            "fds": p.get("fds"),
        }
    try:
        with open("/sys/devices/platform/17000000.gpu/devfreq_dev/cur_freq") as fh:
            out["gpu_freq_hz"] = fh.read().strip()
    except Exception:
        for p in glob.glob("/sys/devices/platform/*.gpu/devfreq*/*cur_freq*") + glob.glob("/sys/devices/gpu.0/devfreq/*/cur_freq"):
            try:
                with open(p) as fh:
                    out["gpu_freq_hz"] = fh.read().strip()
                    break
            except Exception:
                continue
    try:
        with open("/proc/loadavg") as fh:
            out["loadavg"] = fh.read().split()[:3]
    except Exception:
        pass
    return out


async def monitor_loop(run_dir: str, out_jsonl: str, stop_evt: asyncio.Event, period_s: float = 2.0) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(out_jsonl)), exist_ok=True)
    with open(out_jsonl, "a", encoding="utf-8") as fh:
        while not stop_evt.is_set():
            try:
                s = sample_sys(run_dir)
                fh.write(json.dumps(s, ensure_ascii=False) + "\n")
                fh.flush()
            except Exception as exc:
                fh.write(json.dumps({"t": time.time(), "error": repr(exc)}) + "\n")
                fh.flush()
            try:
                await asyncio.wait_for(stop_evt.wait(), timeout=period_s)
            except asyncio.TimeoutError:
                pass


def summarize_samples(path: str) -> Dict[str, Any]:
    rows = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            try:
                rows.append(json.loads(line))
            except Exception:
                pass
    if not rows:
        return {"n": 0}
    out: Dict[str, Any] = {"n": len(rows), "t_start": rows[0]["t"], "t_end": rows[-1]["t"],
                           "duration_s": round(rows[-1]["t"] - rows[0]["t"], 1)}
    for name in ("gateway", "asr", "tts", "llm"):
        rss, fds, th = [], [], []
        first = last = None
        for r in rows:
            p = (r.get("procs") or {}).get(name) or {}
            if p.get("rss_kb") is not None:
                rss.append(float(p["rss_kb"]))
                if first is None:
                    first = p
                last = p
            if p.get("fds") is not None:
                fds.append(float(p["fds"]))
            if p.get("threads") is not None:
                th.append(float(p["threads"]))
        out[name] = {
            "rss_kb": pcts(rss), "fds": pcts(fds), "threads": pcts(th),
            "first": first, "last": last,
            "rss_delta_kb": round(rss[-1] - rss[0], 1) if rss else None,
            "fds_delta": (int(fds[-1] - fds[0]) if fds else None),
            "threads_delta": (int(th[-1] - th[0]) if th else None),
        }
    for key in ("MemAvailable", "SwapUsed"):
        vals = [float(r["meminfo"][key]) for r in rows if (r.get("meminfo") or {}).get(key) is not None]
        if vals:
            out[key + "_kb"] = {"first": vals[0], "last": vals[-1], "min": min(vals), "max": max(vals),
                                "delta": vals[-1] - vals[0]}
    for key in ("gpu_freq_hz", "cpu_freq_khz"):
        vals = [float(r[key]) for r in rows if r.get(key) not in (None, "")]
        if vals:
            out[key] = {"first": vals[0], "last": vals[-1], "min": min(vals), "max": max(vals)}
    for key in ("gpu", "cpu"):
        vals = []
        for r in rows:
            v = (r.get("temps_mC") or {}).get(key)
            try:
                vals.append(float(v))
            except Exception:
                pass
        if vals:
            out["temp_" + key + "_mC"] = {"first": vals[0], "last": vals[-1], "min": min(vals), "max": max(vals)}
    return out


async def run_soak(args: argparse.Namespace) -> int:
    with open(args.manifest, "r", encoding="utf-8") as fh:
        manifest = json.load(fh)
    by_name = {w["name"]: w for w in manifest["wavs"]}
    turn_names = [x for x in args.turns.split(",") if x]
    n_turns = len(turn_names)
    if n_turns < 30:
        raise SystemExit(f"soak requires >=30 turns, got {n_turns}")
    log_tracker = LogTracker(args.log_dir)
    _ = log_tracker.snapshot("init")
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    pcm_dir = args.save_pcm_dir
    if pcm_dir:
        os.makedirs(pcm_dir, exist_ok=True)
    stop_evt = asyncio.Event()
    mon_path = args.monitor_jsonl or os.path.join(os.path.dirname(os.path.abspath(args.out)), "soak_monitor.jsonl")
    if os.path.exists(mon_path):
        os.remove(mon_path)
    mon_task = asyncio.create_task(monitor_loop(args.run_dir, mon_path, stop_evt, period_s=args.monitor_period))
    t_start = time.time()
    turn_rows: List[Dict[str, Any]] = []
    log_totals = {"tts_retry": 0, "tts_tail_cut": 0, "q3_warning_no_eos": 0,
                  "q3_request_failed": 0, "edge_guard": 0, "gw_traceback": 0,
                  "asr_error": 0, "gateway_lines": 0, "turn_end_triggers": {}}
    turn_durations: List[float] = []
    save_indices = set()
    if args.save_pcm_every > 0:
        save_indices = set(range(0, n_turns, args.save_pcm_every))
        save_indices.add(n_turns - 1)
    try:
        for i, name in enumerate(turn_names):
            meta = by_name[name]
            pcm, fmt = load_pcm(os.path.join(args.wav_dir, meta["file"]))
            ws, _ = await open_ws(args.ws)
            log_before = log_tracker.snapshot()
            t_turn0 = time.time()
            save = i in save_indices
            try:
                rec = await probe_turn(
                    ws, pcm, trailing_silence_ms=900.0, explicit_eos=True,
                    timeout=args.timeout, expect_turn=True, save_pcm=save,
                    label=f"soak_{i}_{name}",
                )
            except Exception as exc:
                rec = {"error": f"probe_exc:{exc!r}", "final_received": False, "asr_text": "", "llm_text": ""}
            finally:
                try:
                    await ws.close()
                except Exception:
                    pass
            turn_s = round(time.time() - t_turn0, 2)
            turn_durations.append(turn_s)
            log_delta = diff_snap(log_before, log_tracker.snapshot())
            for k in ("tts_retry", "tts_tail_cut", "q3_warning_no_eos", "q3_request_failed",
                      "edge_guard", "gw_traceback", "asr_error", "gateway_lines"):
                log_totals[k] += int(log_delta.get(k, 0))
            for tk, tv in (log_delta.get("turn_end_triggers") or {}).items():
                log_totals["turn_end_triggers"][tk] = log_totals["turn_end_triggers"].get(tk, 0) + int(tv)
            saved_pcm = None
            if save and pcm_dir and rec.get("_pcm_bytes_store"):
                saved_pcm = os.path.join(pcm_dir, f"soak_t{i:02d}_{name}.pcm")
                with open(saved_pcm, "wb") as fh:
                    fh.write(rec["_pcm_bytes_store"])
            rec.pop("_pcm_bytes_store", None)
            cr = compact_rec(rec)
            c = cer(rec.get("asr_text") or "", meta.get("reference"))
            ex = exact_norm(rec.get("asr_text") or "", meta.get("reference"))
            err = rec.get("error")
            ok = bool(rec.get("final_received") and rec.get("llm_text") and (rec.get("pcm_bytes") or 0) > 0
                      and not err and (rec.get("first_sr") in (None, 24000))
                      and abs(rec.get("clause_audio_mismatch_ms") or 0.0) <= 50.0
                      and (rec.get("barge_in_count") or 0) == 0)
            replay_strict_ok = bool((rec.get("replay_n_gaps") or 0) == 0 and
                                    (rec.get("replay_n_gaps_ge_50") or 0) == 0 and
                                    (rec.get("min_arrival_margin_ms") is None or
                                     float(rec.get("min_arrival_margin_ms")) >= 0.0))
            row = {
                "i": i, "name": name, "category": meta.get("category"),
                "wall_s": turn_s, "input_duration_s": meta.get("duration_s"),
                "input_format": fmt, "reference": meta.get("reference"),
                "asr_cer": c, "asr_exact_norm": ex,
                "gate_pass": ok, "replay_strict_ok": replay_strict_ok,
                "log_delta": log_delta, "rec": cr, "saved_pcm": saved_pcm,
            }
            turn_rows.append(row)
            print(f"[soak] t{i:02d} {name:30s} wall={turn_s:5.1f}s ok={ok} replay={replay_strict_ok} "
                  f"err={err} ttfa={rec.get('client_ttfa_ms')} cer={c} "
                  f"retry={log_delta.get('tts_retry')} trig={log_delta.get('turn_end_triggers')}",
                  flush=True)
            if i < n_turns - 1:
                elapsed = time.time() - t_start
                remaining_turns = n_turns - 1 - i
                remaining_budget = args.soak_seconds - elapsed
                est_turn = max(6.0, sum(turn_durations[-8:]) / min(8, len(turn_durations)))
                target_sleep = (remaining_budget / remaining_turns) - est_turn
                sleep_s = max(args.min_gap, min(args.max_gap, target_sleep))
                print(f"[soak] gap {sleep_s:.1f}s (elapsed={elapsed:.0f}s target={args.soak_seconds}s)", flush=True)
                await asyncio.sleep(sleep_s)
        elapsed = time.time() - t_start
        if elapsed < args.soak_seconds:
            tail = args.soak_seconds - elapsed
            print(f"[soak] tail idle sleep {tail:.1f}s to reach target", flush=True)
            await asyncio.sleep(tail)
    finally:
        stop_evt.set()
        try:
            await mon_task
        except Exception:
            pass
    elapsed = round(time.time() - t_start, 1)
    mon_summary = summarize_samples(mon_path)
    gates_fail = [r for r in turn_rows if not r["gate_pass"]]
    replay_fail = [r for r in turn_rows if not r["replay_strict_ok"]]
    res = {
        "variant": args.variant,
        "ws": args.ws,
        "n_turns": n_turns,
        "elapsed_s": elapsed,
        "target_seconds": args.soak_seconds,
        "turn_durations_s": pcts(turn_durations),
        "n_gate_pass": sum(1 for r in turn_rows if r["gate_pass"]),
        "n_gate_fail": len(gates_fail),
        "gate_fail_indices": [(r["i"], r["name"], r["rec"].get("error")) for r in gates_fail],
        "n_replay_strict_pass": sum(1 for r in turn_rows if r["replay_strict_ok"]),
        "n_replay_strict_fail": len(replay_fail),
        "replay_fail_indices": [(r["i"], r["name"], r["rec"].get("min_arrival_margin_ms"),
                                 r["rec"].get("replay_n_gaps"), r["rec"].get("replay_n_gaps_ge_50"))
                                for r in replay_fail],
        "metrics": {
            "client_ttfa_ms": pcts([r["rec"]["client_ttfa_ms"] for r in turn_rows if isinstance(r["rec"].get("client_ttfa_ms"), (int, float))]),
            "ttfb_text_ms": pcts([r["rec"]["ttfb_text_ms"] for r in turn_rows if isinstance(r["rec"].get("ttfb_text_ms"), (int, float))]),
            "max_gap_ms": pcts([r["rec"]["max_gap_ms"] for r in turn_rows if isinstance(r["rec"].get("max_gap_ms"), (int, float))]),
            "max_underrun_ms": pcts([r["rec"]["max_underrun_ms"] for r in turn_rows if isinstance(r["rec"].get("max_underrun_ms"), (int, float))]),
            "clause_audio_mismatch_ms": pcts([r["rec"]["clause_audio_mismatch_ms"] for r in turn_rows if isinstance(r["rec"].get("clause_audio_mismatch_ms"), (int, float))]),
            "min_arrival_margin_ms": pcts([r["rec"]["min_arrival_margin_ms"] for r in turn_rows if isinstance(r["rec"].get("min_arrival_margin_ms"), (int, float))]),
            "asr_cer": pcts([r["asr_cer"] for r in turn_rows if isinstance(r.get("asr_cer"), (int, float))]),
        },
        "asr_exact_norm_rate": round(
            sum(1 for r in turn_rows if r.get("asr_exact_norm")) / max(1, sum(1 for r in turn_rows if r.get("asr_exact_norm") is not None)), 4),
        "log_totals": log_totals,
        "sysmon": mon_summary,
        "monitor_jsonl": mon_path,
        "health_end": await health_ok(),
        "turns": turn_rows,
    }
    # drift: first vs last third
    third = max(1, n_turns // 3)
    def _m(rows, key):
        v = [r["rec"][key] for r in rows if isinstance(r["rec"].get(key), (int, float))]
        return round(sum(v) / len(v), 1) if v else None
    res["drift_first_vs_last_third"] = {
        k: {"first": _m(turn_rows[:third], k), "last": _m(turn_rows[-third:], k)}
        for k in ("client_ttfa_ms", "max_gap_ms", "max_underrun_ms", "clause_audio_mismatch_ms")
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=2)
    print(f"[soak] wrote {args.out} elapsed={elapsed}s gate_pass={res['n_gate_pass']}/{n_turns} "
          f"replay_strict={res['n_replay_strict_pass']}/{n_turns}", flush=True)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ws", default="ws://127.0.0.1:18400/ws/voice")
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--wav-dir", required=True)
    ap.add_argument("--log-dir", required=True)
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--variant", default="E")
    ap.add_argument("--out", required=True)
    ap.add_argument("--monitor-jsonl", default="")
    ap.add_argument("--monitor-period", type=float, default=2.0)
    ap.add_argument("--save-pcm-dir", default="")
    ap.add_argument("--save-pcm-every", type=int, default=6)
    ap.add_argument("--turns", default="")
    ap.add_argument("--soak-seconds", type=float, default=1290.0)
    ap.add_argument("--min-gap", type=float, default=2.0)
    ap.add_argument("--max-gap", type=float, default=60.0)
    ap.add_argument("--timeout", type=float, default=90.0)
    args = ap.parse_args()
    if not args.turns:
        raise SystemExit("--turns required (comma list of >=30 manifest names)")
    return asyncio.run(run_soak(args))


if __name__ == "__main__":
    raise SystemExit(main())
