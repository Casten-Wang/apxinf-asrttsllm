#!/usr/bin/env python3
"""NX isolated degraded-audio + true barge-in runner.

Runs the deterministic matrix from degraded_manifest.json against the isolated
NX stack (ports 18400-18404 only, production 8100-8104 refused) under
nx_locked.sh, using the same StackManager as run_p1_ab.py.

Variants are staged apps under <run_dir>/work/apps/<variant>:
  E = best (patches spec_turn,llm_hold,clause_split,text_endpoint,tts_punct + streaming)
  A = baseline (base patches + LLM_STOP_DURING_TTS=0)

Writes per-case rows to metrics.jsonl, per-case JSON + log deltas + output PCM,
a 1 Hz sysmon.jsonl (mem/swap/GPU clock/RSS), summary.json, cleanup.json.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_p1_ab as rp  # noqa: E402
import wavlib  # noqa: E402

FINAL_DIR = "/home/wwxq/apxopt/results/nx_system/final_v2"
PRODUCTION_PORTS = {8100, 8101, 8102, 8103, 8104}
ISOLATED_PORTS = {
    "PORT_GATEWAY": 18400,
    "PORT_ASR": 18401,
    "PORT_LLM": 18402,
    "PORT_TTS_HTTP": 18403,
    "PORT_TTS": 18404,
}
PUNCT_CHARS = set(
    " \t\r\n，。！？、；：,.!?;:\"'“”‘’（）()《》<>【】[]—…-·~～"
)


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def sha256_file(path: str) -> Optional[str]:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


def write_json(path: str, obj: Any) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def norm_text(s: Any) -> str:
    return "".join(ch for ch in str(s or "").lower() if ch not in PUNCT_CHARS)


def levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost))
        prev = cur
    return prev[-1]


def cer(ref: Any, hyp: Any) -> Optional[float]:
    r = norm_text(ref)
    h = norm_text(hyp)
    if not r and not h:
        return 0.0
    if not r:
        return 1.0
    return round(levenshtein(r, h) / float(len(r)), 4)


def pcts(vals: List[float]) -> Dict[str, Any]:
    vals = [float(v) for v in vals if v is not None and math.isfinite(float(v))]
    if not vals:
        return {"n": 0}
    s = sorted(vals)
    p90 = s[min(len(s) - 1, int(round(0.9 * (len(s) - 1))))]
    return {
        "n": len(s),
        "min": round(s[0], 2),
        "p50": round(s[len(s) // 2], 2),
        "p90": round(p90, 2),
        "max": round(s[-1], 2),
        "mean": round(sum(s) / len(s), 2),
    }


# ---------------------------------------------------------------------------
# sysmon thread
# ---------------------------------------------------------------------------
def read_meminfo_kb() -> Dict[str, int]:
    out: Dict[str, int] = {}
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as fh:
            for ln in fh:
                parts = ln.split()
                if len(parts) >= 2 and parts[0].endswith(":"):
                    try:
                        out[parts[0][:-1]] = int(parts[1])
                    except Exception:
                        pass
    except Exception:
        pass
    return out


def find_gpu_freq_paths() -> List[str]:
    import glob

    cands = []
    for pat in (
        "/sys/devices/platform/*.gpu/devfreq/*/cur_freq",
        "/sys/devices/platform/*.gpu/devfreq*/cur_freq",
        "/sys/devices/*.gpu/devfreq/*/cur_freq",
        "/sys/class/devfreq/*/cur_freq",
    ):
        cands.extend(glob.glob(pat))
    seen = []
    for p in cands:
        if p not in seen:
            seen.append(p)
    return seen


def read_proc_rss_kb(pid: Optional[int]) -> Optional[int]:
    if not pid:
        return None
    try:
        with open(f"/proc/{pid}/status", "r", encoding="utf-8") as fh:
            for ln in fh:
                if ln.startswith("VmRSS:"):
                    return int(ln.split()[1])
    except Exception:
        return None
    return None


def read_pid(path: str) -> Optional[int]:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            s = fh.read().strip()
        return int(s) if s else None
    except Exception:
        return None


class Sysmon(threading.Thread):
    def __init__(self, out_path: str, stack_run_dir: str, interval: float = 1.0) -> None:
        super().__init__(daemon=True)
        self.out_path = out_path
        self.stack_run_dir = stack_run_dir
        self.interval = interval
        self.stop_evt = threading.Event()
        self.gpu_paths = find_gpu_freq_paths()

    def run(self) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(self.out_path)), exist_ok=True)
        with open(self.out_path, "a", encoding="utf-8") as fh:
            while not self.stop_evt.is_set():
                now_p = time.perf_counter()
                mem = read_meminfo_kb()
                row: Dict[str, Any] = {
                    "ts": utc_now(),
                    "t_perf": round(now_p, 6),
                    "mem_total_kb": mem.get("MemTotal"),
                    "mem_available_kb": mem.get("MemAvailable"),
                    "mem_free_kb": mem.get("MemFree"),
                    "swap_total_kb": mem.get("SwapTotal"),
                    "swap_free_kb": mem.get("SwapFree"),
                }
                if mem.get("SwapTotal") is not None and mem.get("SwapFree") is not None:
                    row["swap_used_kb"] = mem["SwapTotal"] - mem["SwapFree"]
                gpu: Dict[str, Any] = {}
                for p in self.gpu_paths:
                    try:
                        with open(p, "r", encoding="utf-8") as gf:
                            gpu[p] = int(gf.read().strip())
                    except Exception:
                        pass
                row["gpu_freq_paths"] = gpu
                vals = list(gpu.values())
                if vals:
                    row["gpu_cur_freq_min"] = min(vals)
                    row["gpu_cur_freq_max"] = max(vals)
                rss = {}
                for svc in ("gateway", "asr", "tts", "llm"):
                    pid = read_pid(os.path.join(self.stack_run_dir, f"{svc}.pid"))
                    r = read_proc_rss_kb(pid)
                    if r is not None:
                        rss[svc] = r
                row["rss_kb"] = rss
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                fh.flush()
                self.stop_evt.wait(self.interval)

    def stop(self) -> None:
        self.stop_evt.set()


# ---------------------------------------------------------------------------
# audio analysis / roundtrip ASR
# ---------------------------------------------------------------------------
def tail_silence_ms(x: np.ndarray, sr: int) -> float:
    if len(x) == 0:
        return 0.0
    fl = max(1, int(round(sr * 0.02)))
    nf = len(x) // fl
    if nf == 0:
        return 0.0
    fr = x[: nf * fl].reshape(nf, fl)
    rms = np.sqrt(np.mean(fr.astype(np.float64) ** 2, axis=1))
    mx = float(rms.max()) if len(rms) else 0.0
    thr = max(0.003, 0.03 * mx)
    cnt = 0
    for i in range(nf - 1, -1, -1):
        if rms[i] <= thr:
            cnt += 1
        else:
            break
    return round(cnt * fl / float(sr) * 1000.0, 1)


def analyze_pcm_file(pcm_path: str, sr: int) -> Dict[str, Any]:
    try:
        with open(pcm_path, "rb") as fh:
            data = fh.read()
        if len(data) < 2:
            return {"error": "empty_pcm", "bytes": len(data)}
        arr = np.frombuffer(data[: len(data) - (len(data) % 2)], dtype="<i2").astype(
            np.float32
        ) / 32768.0
        st = wavlib.audio_stats(arr, sr)
        st["bytes"] = len(data)
        st["sr"] = sr
        st["tail_silence_ms"] = tail_silence_ms(arr, sr)
        # clip counts at int16 extremes
        raw = np.frombuffer(data[: len(data) - (len(data) % 2)], dtype="<i2")
        st["clip_samples"] = int(np.sum((raw >= 32767) | (raw <= -32768)))
        st["peak_abs_int16"] = int(np.max(np.abs(raw.astype(np.int32)))) if len(raw) else 0
        return st
    except Exception as exc:
        return {"error": f"{type(exc).__name__}:{exc}"}


def roundtrip_asr(pcm_path: str, sr: int, asr_port: int = 18401) -> Dict[str, Any]:
    try:
        with open(pcm_path, "rb") as fh:
            data = fh.read()
        if len(data) < 320:
            return {"text": "", "error": "too_short_pcm"}
        raw = np.frombuffer(data[: len(data) - (len(data) % 2)], dtype="<i2")
        x = raw.astype(np.float32) / 32768.0
        if sr != 16000:
            x = wavlib.resample_fft(x, sr, 16000)
        s16 = np.clip(np.round(x * 32767.0), -32768, 32767).astype("<i2").tobytes()
        url = f"http://127.0.0.1:{asr_port}/transcribe_pcm?sample_rate=16000&format=s16le"
        req = urllib.request.Request(
            url, data=s16, headers={"Content-Type": "application/octet-stream"}, method="POST"
        )
        t0 = time.perf_counter()
        with urllib.request.urlopen(req, timeout=120.0) as resp:
            d = json.loads(resp.read().decode("utf-8", errors="replace"))
        return {
            "text": d.get("text") or "",
            "asr_ms": d.get("asr_ms"),
            "wall_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        }
    except Exception as exc:
        return {"text": "", "error": f"{type(exc).__name__}:{exc}"}


# ---------------------------------------------------------------------------
# log parsing / delta reader
# ---------------------------------------------------------------------------
class LogTailer:
    def __init__(self, log_dir: str) -> None:
        self.log_dir = log_dir
        self.offsets: Dict[str, int] = {"gateway": 0, "tts": 0, "asr": 0, "llm": 0}

    def reset_to_end(self) -> None:
        for svc in ("gateway", "tts", "asr", "llm"):
            p = os.path.join(self.log_dir, f"{svc}.log")
            try:
                self.offsets[svc] = os.path.getsize(p)
            except Exception:
                self.offsets[svc] = 0

    def read_delta(self, svc: str) -> str:
        p = os.path.join(self.log_dir, f"{svc}.log")
        try:
            size = os.path.getsize(p)
        except Exception:
            return ""
        off = int(self.offsets.get(svc, 0))
        if size < off:
            off = 0
        try:
            with open(p, "rb") as fh:
                fh.seek(off)
                data = fh.read()
            self.offsets[svc] = size
            return data.decode("utf-8", errors="replace")
        except Exception:
            return ""


def parse_case_logs(gw: str, tts: str, asr: str, llm: str) -> Dict[str, Any]:
    gw_retry_lines = [ln for ln in gw.splitlines() if "[gw-tts] retry clause=" in ln]
    gw_tailcut_lines = [ln for ln in gw.splitlines() if "[gw-tts] tail-cut clause=" in ln]
    gw_ttfa_lines = [ln for ln in gw.splitlines() if "[gw] ttfa=" in ln]
    gw_turn_end_lines = [ln for ln in gw.splitlines() if "[gw] turn_end" in ln]
    gw_err_lines = [
        ln
        for ln in gw.splitlines()
        if re.search(r"\bERROR\b|Traceback \(most recent call last\)|Unhandled exception|Exception", ln)
    ]
    tts_q3_texts = [ln for ln in tts.splitlines() if "[q3tts] text=" in ln]
    tts_noeos = [ln for ln in tts.splitlines() if "no eos" in ln.lower() or "no_eos" in ln.lower()]
    tts_err_lines = [
        ln
        for ln in tts.splitlines()
        if re.search(r"\bERROR\b|Traceback \(most recent call last\)|Unhandled exception", ln)
    ]
    asr_err_lines = [
        ln
        for ln in asr.splitlines()
        if re.search(r"\bERROR\b|Traceback \(most recent call last\)|Unhandled exception", ln)
    ]
    llm_err_lines = [
        ln
        for ln in llm.splitlines()
        if re.search(r"\bERROR\b|Traceback \(most recent call last\)|Unhandled exception", ln)
    ]
    gw_parsed = rp.parse_gateway_log(gw)
    tts_parsed = rp.parse_tts_log(tts)
    spec_adopt_vals = []
    for ln in gw_ttfa_lines:
        m = re.search(r"spec_adopt=(\d+)", ln)
        if m:
            spec_adopt_vals.append(int(m.group(1)))
    return {
        "gw_retry_count": len(gw_retry_lines),
        "gw_retry_samples": [x[:220] for x in gw_retry_lines[:4]],
        "gw_tail_cut_count": len(gw_tailcut_lines),
        "gw_tail_cut_samples": [x[:220] for x in gw_tailcut_lines[:4]],
        "gw_tts_idle_timeout_count": len(re.findall(r"tts_idle_timeout", gw, re.I)),
        "gw_ttfa_line_count": len(gw_ttfa_lines),
        "gw_turn_end_count": len(gw_turn_end_lines),
        "gw_turn_end_triggers": [
            (re.search(r"trigger=(\S+)", ln).group(1) if re.search(r"trigger=(\S+)", ln) else None)
            for ln in gw_turn_end_lines
        ],
        "gw_asr_spec_true_count": int(re.findall(r"asr spec=True", gw).__len__()),
        "gw_asr_used_true_count": int(re.findall(r"used=True", gw).__len__()),
        "gw_spec_adopt_1_count": sum(1 for v in spec_adopt_vals if v == 1),
        "gw_spec_adopt_0_count": sum(1 for v in spec_adopt_vals if v == 0),
        "gw_llm_sigstop_count": len(re.findall(r"llm_sigstop", gw)),
        "gw_llm_sigcont_count": len(re.findall(r"llm_sigcont", gw)),
        "gw_error_count": len(gw_err_lines),
        "gw_error_samples": [x[:220] for x in gw_err_lines[:4]],
        "gw_trace_line_count": gw_parsed.get("trace_lines"),
        "tts_complete_true_count": tts_parsed.get("complete_true"),
        "tts_incomplete_count": tts_parsed.get("incomplete"),
        "tts_no_eos_warnings": len(tts_noeos),
        "tts_q3_text_count": len(tts_q3_texts),
        "tts_error_count": len(tts_err_lines),
        "tts_error_samples": [x[:220] for x in tts_err_lines[:4]],
        "asr_error_count": len(asr_err_lines),
        "llm_error_count": len(llm_err_lines),
        "logs_total_error_count": len(gw_err_lines)
        + len(tts_err_lines)
        + len(asr_err_lines)
        + len(llm_err_lines),
    }


# ---------------------------------------------------------------------------
# manifest / specs
# ---------------------------------------------------------------------------
def build_spec(case: Dict[str, Any], work_dir: str) -> Dict[str, Any]:
    if case.get("kind") == "bargein":
        qdir = os.path.join(work_dir, case.get("query_wav_rel_dir") or "base_wavs")
        qpath = os.path.join(qdir, case["query_wav"])
        inj = json.loads(json.dumps(case.get("injection") or {}))
        pinfo = inj.get("phrase_info")
        if isinstance(pinfo, dict) and pinfo.get("wav"):
            pdir = os.path.join(work_dir, pinfo.get("wav_rel_dir") or "barge_wavs")
            pinfo["wav"] = os.path.join(pdir, pinfo["wav"])
        if isinstance(pinfo, dict) and pinfo.get("wav") and not os.path.isfile(pinfo["wav"]):
            raise FileNotFoundError(f"injection phrase wav missing: {pinfo['wav']}")
        fu = None
        if case.get("followup"):
            f = json.loads(json.dumps(case["followup"]))
            fdir = os.path.join(work_dir, f.get("wav_rel_dir") or "base_wavs")
            f["wav"] = os.path.join(fdir, f["wav"])
            fu = f
        spec = {
            "mode": "bargein",
            "case_id": case["case_id"],
            "query_wav": qpath,
            "injection": inj,
            "probe": case.get("probe") or {},
        }
        if fu:
            spec["followup"] = fu
        return spec
    wdir = os.path.join(work_dir, case.get("wav_rel_dir") or "corpus_wavs")
    wav_path = os.path.join(wdir, case["wav"])
    return {"mode": "turn", "case_id": case["case_id"], "wav": wav_path, "probe": case.get("probe") or {}}


def enrich_turn_row(
    row: Dict[str, Any],
    case: Dict[str, Any],
    pcm_path: Optional[str],
    asr_port: int,
    probe_log_prefix: Optional[str] = None,
) -> Dict[str, Any]:
    ref = case.get("reference_text") or ""
    asr_t = row.get("asr_text") or ""
    row["reference_text"] = ref
    row["asr_exact_raw"] = (asr_t.strip() == ref.strip())
    row["asr_exact_norm"] = (norm_text(asr_t) == norm_text(ref))
    row["asr_exact"] = row["asr_exact_norm"]
    row["asr_cer_norm"] = cer(ref, asr_t)
    row["asr_cer_raw"] = round(
        levenshtein(asr_t.strip(), ref.strip()) / max(1, len(ref.strip())), 4
    )
    row["asr_exact_match_vs_ref"] = bool(row["asr_exact_norm"])
    row["false_cut"] = bool(
        int(row.get("barge_in_count") or 0) > 0
        or int(row.get("asr_final_count") or 0) > 1
        or int(row.get("llm_final_count") or 0) > 1
    )
    row["no_llm_reply"] = not bool((row.get("llm_text") or "").strip())
    if pcm_path and os.path.isfile(pcm_path):
        sr = int(row.get("pcm_sr") or 24000)
        row["out_audio"] = analyze_pcm_file(pcm_path, sr)
        rt = roundtrip_asr(pcm_path, sr, asr_port=asr_port)
        row["roundtrip_asr_text"] = rt.get("text", "")
        row["roundtrip_asr_ms"] = rt.get("asr_ms")
        row["roundtrip_wall_ms"] = rt.get("wall_ms")
        row["roundtrip_error"] = rt.get("error")
        if (row.get("llm_text") or "").strip():
            row["roundtrip_cer_norm"] = cer(row["llm_text"], rt.get("text", ""))
        else:
            row["roundtrip_cer_norm"] = None
    # replay simulation by suite2 method
    try:
        rep = rp.simulate_playback_from_probe(row)
        row["replay"] = rep
    except Exception as exc:
        row["replay"] = {"error": f"{type(exc).__name__}:{exc}"}
    return row


def enrich_bargein_row(
    row: Dict[str, Any],
    case: Dict[str, Any],
    pcm_dir: str,
    asr_port: int,
) -> Dict[str, Any]:
    case_id = case["case_id"]
    inj = case.get("injection") or {}
    pinfo = inj.get("phrase_info") or {}
    phrase_text = pinfo.get("text") or ""
    row["query_text_expected"] = case.get("query_text") or ""
    row["query_asr_exact_norm"] = norm_text(row.get("query_asr_text")) == norm_text(
        case.get("query_text") or ""
    )
    row["query_asr_cer_norm"] = cer(case.get("query_text") or "", row.get("query_asr_text") or "")
    asr_after = row.get("asr_after_inject") or []
    row["inject_asr_text"] = asr_after[-1]["text"] if asr_after else ""
    row["inject_asr_exact_norm"] = (
        norm_text(row["inject_asr_text"]) == norm_text(phrase_text) if phrase_text else None
    )
    row["inject_asr_cer_norm"] = (
        cer(phrase_text, row["inject_asr_text"]) if phrase_text else None
    )
    row["followup_text_expected"] = (case.get("followup") or {}).get("text") or ""

    # per-epoch PCM analysis + roundtrip ASR
    old_ep = row.get("old_epoch")
    new_text = row.get("new_turn_llm_text") or ""
    old_text = row.get("old_turn_llm_text") or ""
    deltas_by_ep = row.get("llm_deltas_by_epoch") or {}
    for seg in row.get("pcm_segments") or []:
        f = seg.get("file")
        if not f or not os.path.isfile(f):
            continue
        sr = int(seg.get("sr") or 24000)
        seg["out_audio"] = analyze_pcm_file(f, sr)
        ep = seg.get("epoch")
        expected = ""
        if ep == old_ep:
            expected = old_text or deltas_by_ep.get(str(ep), "")
        elif ep == row.get("new_turn_final_epoch") and new_text:
            expected = new_text
        else:
            expected = deltas_by_ep.get(str(ep), "") or new_text
        rt = roundtrip_asr(f, sr, asr_port=asr_port)
        seg["roundtrip_asr_text"] = rt.get("text", "")
        seg["roundtrip_asr_ms"] = rt.get("asr_ms")
        seg["roundtrip_error"] = rt.get("error")
        seg["expected_llm_text"] = expected[:600]
        if expected:
            seg["roundtrip_cer_norm"] = cer(expected, rt.get("text", ""))
        else:
            seg["roundtrip_cer_norm"] = None

    fu = row.get("followup")
    if isinstance(fu, dict):
        fu_file = fu.get("pcm_file")
        if fu_file and os.path.isfile(fu_file):
            sr = int(fu.get("pcm_sr") or 24000)
            fu["out_audio"] = analyze_pcm_file(fu_file, sr)
            rt = roundtrip_asr(fu_file, sr, asr_port=asr_port)
            fu["roundtrip_asr_text"] = rt.get("text", "")
            fu["roundtrip_asr_ms"] = rt.get("asr_ms")
            fu["roundtrip_error"] = rt.get("error")
            if (fu.get("llm_text") or "").strip():
                fu["roundtrip_cer_norm"] = cer(fu["llm_text"], rt.get("text", ""))
            else:
                fu["roundtrip_cer_norm"] = None
        exp_fu = row.get("followup_text_expected") or ""
        fu_asr = fu.get("asr_text") or ""
        fu["followup_asr_exact_norm"] = norm_text(fu_asr) == norm_text(exp_fu)
        fu["followup_asr_cer_norm"] = cer(exp_fu, fu_asr)
        fu["followup_text_expected"] = exp_fu
        try:
            fu["replay"] = rp.simulate_playback_from_probe(fu)
        except Exception as exc:
            fu["replay"] = {"error": f"{type(exc).__name__}:{exc}"}
        fu["false_cut"] = bool(
            int(fu.get("barge_in_count") or 0) > 0
            or int(fu.get("asr_final_count") or 0) > 1
            or int(fu.get("llm_final_count") or 0) > 1
        )
        # context keywords for f_context follow-up
        if case_id == "bi_context_followup":
            txt = str(fu.get("llm_text") or "")
            fu["context_has_story_ref"] = any(
                k in txt for k in ("小猫", "故事", "猫", "三句话", "小猫")
            )
    return row


# ---------------------------------------------------------------------------
# cleanup / verify
# ---------------------------------------------------------------------------
def scan_workers_for_prefix(prefix: str) -> List[Dict[str, Any]]:
    out = []
    try:
        pids = [int(x) for x in os.listdir("/proc") if x.isdigit()]
    except Exception:
        return out
    mypid = os.getpid()
    for pid in pids:
        if pid == mypid:
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as fh:
                cmd = fh.read().replace(b"\x00", b" ").decode("utf-8", "replace")
            if prefix in cmd and "degraded_runner.py" not in cmd:
                out.append({"pid": pid, "cmdline": cmd[:240]})
        except Exception:
            continue
    return out


def cleanup_and_verify(
    run_dir: str,
    marker_path: str,
    stack_run_dir: str,
    cm: Optional[rp.StackManager],
    marker_obj: Dict[str, Any],
) -> Dict[str, Any]:
    res: Dict[str, Any] = {"ts": utc_now(), "run_dir": run_dir}
    stop_res: Dict[str, Any] = {}
    if cm is not None:
        try:
            stop_res = cm.stop_all(quiet=False)
        except Exception as exc:
            stop_res = {"error": f"{type(exc).__name__}:{exc}"}
    res["stop_all"] = stop_res
    # verify ports
    ports_status = {}
    for k, p in ISOLATED_PORTS.items():
        if k == "PORT_TTS_HTTP":
            continue  # reserved/unused
        ports_status[str(p)] = {
            "free": bool(rp.is_port_free(p)),
            "strict_free": bool(rp.is_port_strict_free(p)),
            "connectable": bool(rp.port_connectable(p, timeout=0.15)),
        }
    res["ports"] = ports_status
    res["ports_all_free"] = all(
        v["free"] and not v["connectable"] for v in ports_status.values()
    )
    # leftover pids in stack run dir
    leftover_pidfiles = []
    try:
        for fn in os.listdir(stack_run_dir):
            if fn.endswith(".pid"):
                leftover_pidfiles.append(fn)
    except Exception:
        pass
    res["leftover_pidfiles"] = leftover_pidfiles
    res["leftover_workers"] = scan_workers_for_prefix(os.path.join(run_dir, "work", "apps"))
    # marker removal only after verified stop + ports free
    all_stopped = False
    if isinstance(stop_res, dict):
        all_stopped = bool(stop_res.get("all_verified_stopped"))
    elif cm is None:
        # Startup failed before any isolated stack was launched by this run.
        all_stopped = True
    res["all_verified_stopped"] = all_stopped
    marker_removed = False
    if all_stopped and res["ports_all_free"]:
        try:
            with open(marker_path, "r", encoding="utf-8") as fh:
                mk = json.load(fh)
            if mk.get("run_id") == marker_obj.get("run_id"):
                os.remove(marker_path)
                marker_removed = True
        except FileNotFoundError:
            marker_removed = True
        except Exception as exc:
            res["marker_error"] = str(exc)
    res["marker_removed"] = marker_removed
    res["marker_exists_after"] = os.path.exists(marker_path)
    try:
        res["runtime_exists_after"] = os.path.exists(
            os.path.join(os.path.dirname(stack_run_dir), "runtime.json")
        )
    except Exception:
        res["runtime_exists_after"] = None
    write_json(os.path.join(run_dir, "cleanup.json"), res)
    return res


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--work-dir", default="")
    ap.add_argument("--manifest", default="")
    ap.add_argument("--apps-dir", default="")
    ap.add_argument("--variants", default="E,A")
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument(
        "--smoke-cases",
        default="clean_w00_weather,bi_control_w04,bi_true_stop_early",
    )
    ap.add_argument("--cases", default="", help="optional comma-separated case_id filter")
    ap.add_argument("--only-kind", default="", help="optional 'degraded' or 'bargein'")
    ap.add_argument("--final-dir", default=FINAL_DIR)
    ap.add_argument("--probe-timeout-degraded", type=float, default=0.0)
    ap.add_argument("--probe-timeout-bargein", type=float, default=90.0)
    ap.add_argument("--no-marker", action="store_true")
    ap.add_argument("--skip-tts-restart", action="store_true")
    args = ap.parse_args()

    run_dir = os.path.abspath(args.run_dir)
    work_dir = args.work_dir or os.path.join(run_dir, "work")
    manifest_path = args.manifest or os.path.join(work_dir, "degraded_manifest.json")
    apps_dir = args.apps_dir or os.path.join(work_dir, "apps")
    final_dir = args.final_dir
    stack_run_dir = os.path.join(run_dir, "stack", "run")
    bundle_dir = os.path.dirname(os.path.abspath(__file__))
    probe_script = os.path.join(bundle_dir, "degraded_probe.py")
    os.makedirs(run_dir, exist_ok=True)
    os.makedirs(work_dir, exist_ok=True)

    def log(msg: str) -> None:
        print(f"[degraded] {msg}", flush=True)

    run_id = os.path.basename(run_dir)
    marker_path = os.path.join(final_dir, ".active_run.json")
    if not args.no_marker and os.path.exists(marker_path):
        log(f"ERROR: active marker exists at {marker_path}; refusing to start")
        return 3
    marker_obj = {
        "run_id": run_id,
        "run_dir": run_dir,
        "work_dir": work_dir,
        "stack_run_dir": stack_run_dir,
        "started_ts": utc_now(),
        "pid": os.getpid(),
        "mode": "degraded",
    }
    if not os.environ.get("NX_SYSTEM_UNDER_LOCK"):
        log("WARNING: NX_SYSTEM_UNDER_LOCK not set in env (should run under nx_locked.sh)")
    with open(manifest_path, "r", encoding="utf-8") as fh:
        manifest = json.load(fh)
    matrix = manifest.get("matrix") or []
    if not matrix:
        log("ERROR: manifest has no matrix")
        return 2

    variants_sel = [v.strip() for v in str(args.variants).split(",") if v.strip()]
    smoke_ids = set(x.strip() for x in args.smoke_cases.split(",") if x.strip())
    case_filter = set(x.strip() for x in args.cases.split(",") if x.strip())

    def selected_cases(vid: str) -> List[Dict[str, Any]]:
        out = []
        for c in matrix:
            if vid not in (c.get("run_on") or [vid]):
                continue
            if args.only_kind and c.get("kind") != args.only_kind:
                continue
            if case_filter and c["case_id"] not in case_filter:
                continue
            if args.smoke and c["case_id"] not in smoke_ids:
                continue
            out.append(c)
        return out

    # environment / config: match suite2 best env (stack-level warm buckets etc.)
    raw_env = dict(os.environ)
    raw_env["LLM_BIN"] = raw_env.get("LLM_BIN") or "/home/wwxq/apxopt/libs/llm/apxinf-llm-server-r2f"
    raw_env["APXINF_LLM_WARM_BUCKETS"] = raw_env.get("APXINF_LLM_WARM_BUCKETS") or "1"
    raw_env["APXINF_TTS_PREFILL_GRAPH_BUCKETS"] = (
        raw_env.get("APXINF_TTS_PREFILL_GRAPH_BUCKETS") or "2"
    )
    cfg = rp.resolve_config(raw_env)
    base_env = rp.strip_arm_env(raw_env)
    log(f"run_dir={run_dir} cfg ports={ {k: cfg[k] for k in ISOLATED_PORTS} }")
    log(f"manifest={manifest_path} sha256={sha256_file(manifest_path)} cases={len(matrix)}")

    # marker
    if not args.no_marker:
        os.makedirs(final_dir, exist_ok=True)
        write_json(marker_path, marker_obj)
    sysmon_path = os.path.join(run_dir, "sysmon.jsonl")
    sysmon = Sysmon(sysmon_path, stack_run_dir, interval=1.0)
    sysmon.start()

    cm: Optional[rp.StackManager] = None
    cleanup_res: Dict[str, Any] = {}
    metrics_path = os.path.join(run_dir, "metrics.jsonl")
    rows: List[Dict[str, Any]] = []
    run_summary: Dict[str, Any] = {
        "suite": "degraded-audio-bargein-2026-12-18",
        "run_id": run_id,
        "started_ts": utc_now(),
        "argv": sys.argv,
        "run_dir": run_dir,
        "manifest_sha256": sha256_file(manifest_path),
        "variants": variants_sel,
        "smoke": bool(args.smoke),
        "sysmon_path": sysmon_path,
        "startup": {},
        "variant_runs": {},
        "errors": [],
    }
    t_all0 = time.perf_counter()

    # load variant configs from manifest (with fallback defaults)
    manifest_variants = manifest.get("variants") or {}

    def variant_cfg(vid: str) -> Dict[str, Any]:
        base = dict(manifest_variants.get(vid) or {})
        env = dict(base.get("env") or {})
        env.setdefault("GW_TRACE", "1")
        env.setdefault("GW_LLM_TEMPERATURE", "0")
        tts_env = dict(base.get("tts_env") or {})
        return {"app_dir": os.path.join(apps_dir, vid), "env": env, "tts_env": tts_env}

    logtailer = LogTailer(os.path.join(run_dir, "stack", "run", "logs"))
    try:
        first_vid = variants_sel[0] if variants_sel else "E"
        first_app = variant_cfg(first_vid)["app_dir"]
        if not os.path.isdir(os.path.join(first_app, "gateway")):
            raise RuntimeError(f"staged app missing: {first_app}")
        cm = rp.StackManager(cfg, base_env, args, stack_run_dir)
        log(f"starting isolated stack (boot app {first_app}) ...")
        t0 = time.perf_counter()
        st = cm.start_stack(first_app, "degraded_boot")
        boot_s = round(time.perf_counter() - t0, 2)
        run_summary["startup"] = {
            "elapsed_s": boot_s,
            "stack_run_dir": stack_run_dir,
            "ports": {k: cfg[k] for k in ISOLATED_PORTS},
        }
        log(f"stack booted in {boot_s}s")

        for vid in variants_sel:
            vc = variant_cfg(vid)
            app_dir = vc["app_dir"]
            log(f"=== variant {vid}: switching TTS + gateway app={app_dir} ===")
            var_info: Dict[str, Any] = {
                "app_dir": app_dir,
                "gateway_env": vc["env"],
                "tts_env": vc["tts_env"],
                "started_ts": utc_now(),
                "cases": [],
                "errors": [],
            }
            t_sw = time.perf_counter()
            try:
                if not args.skip_tts_restart:
                    tts_info = cm.restart_tts(vc["tts_env"], app_dir)
                    var_info["tts_restart"] = {
                        "ready_s": tts_info.get("ready_s"),
                        "restart_s": tts_info.get("restart_s"),
                    }
                    log(f"TTS restarted {var_info['tts_restart']}")
                gw_info = cm.restart_gateway(vc["env"], app_dir)
                var_info["gateway_restart"] = {
                    "ready_s": gw_info.get("ready_s"),
                    "restart_s": gw_info.get("restart_s"),
                }
                log(f"gateway restarted {var_info['gateway_restart']}")
                cm.require_healthy()
                var_info["switch_s"] = round(time.perf_counter() - t_sw, 2)
            except Exception as exc:
                msg = f"variant_switch {vid} failed: {type(exc).__name__}:{exc}"
                log(msg)
                var_info["errors"].append(msg)
                run_summary["errors"].append(msg)
                run_summary["variant_runs"][vid] = var_info
                raise
            logtailer.reset_to_end()

            cases_v = selected_cases(vid)
            log(f"variant {vid}: {len(cases_v)} cases")
            for idx, case in enumerate(cases_v):
                cid = case["case_id"]
                kind = case.get("kind") or "degraded"
                spec = build_spec(case, work_dir)
                spec_path = os.path.join(run_dir, "specs", vid, f"{cid}.json")
                write_json(spec_path, spec)
                out_json = os.path.join(run_dir, "cases", vid, f"{cid}.json")
                os.makedirs(os.path.dirname(out_json), exist_ok=True)
                pcm_dir = os.path.join(run_dir, "pcm", vid, cid)
                os.makedirs(pcm_dir, exist_ok=True)
                probe_log = os.path.join(run_dir, "logs", "probe", vid, f"{cid}.log")
                os.makedirs(os.path.dirname(probe_log), exist_ok=True)
                if kind == "bargein":
                    p_timeout = float(args.probe_timeout_bargein)
                else:
                    dur_s = float(case.get("duration_ms") or 5000.0) / 1000.0
                    p_timeout = (
                        float(args.probe_timeout_degraded)
                        if args.probe_timeout_degraded > 0
                        else max(60.0, dur_s * 4.0 + 35.0)
                    )
                cmd = [
                    cfg["NX_STACK_PY"],
                    probe_script,
                    "--ws",
                    f"ws://127.0.0.1:{cfg['PORT_GATEWAY']}/ws/voice",
                    "--spec",
                    spec_path,
                    "--json-out",
                    out_json,
                    "--label",
                    cid,
                    "--timeout",
                    str(p_timeout),
                    "--save-pcm-dir",
                    pcm_dir,
                ]
                log(f"[{vid} {idx+1}/{len(cases_v)}] {cid} ({kind}/{case.get('category')}) ...")
                try:
                    cm.require_healthy()
                except Exception as exc:
                    msg = f"health_failed_before_{cid}: {exc}"
                    log(msg)
                    var_info["errors"].append(msg)
                    run_summary["errors"].append(msg)
                    break
                t_case0 = time.perf_counter()
                try:
                    proc = subprocess.run(
                        cmd,
                        capture_output=True,
                        text=True,
                        timeout=p_timeout + 45.0,
                        env=raw_env,
                    )
                    rc = proc.returncode
                    stdout = proc.stdout
                    stderr = proc.stderr
                except subprocess.TimeoutExpired as exc:
                    rc = -9
                    stdout = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
                    stderr = (exc.stderr or "") if isinstance(exc.stderr, str) else ""
                    stderr += "\n[runner] probe subprocess timeout"
                case_wall_s = round(time.perf_counter() - t_case0, 2)
                with open(probe_log, "w", encoding="utf-8") as fh:
                    fh.write(f"$ {' '.join(cmd)}\n--- stdout ---\n{stdout}\n--- stderr ---\n{stderr}\n--- rc={rc} wall={case_wall_s}s ---\n")
                gw_delta = logtailer.read_delta("gateway")
                tts_delta = logtailer.read_delta("tts")
                asr_delta = logtailer.read_delta("asr")
                llm_delta = logtailer.read_delta("llm")
                clog_dir = os.path.join(run_dir, "logs", "cases", vid)
                os.makedirs(clog_dir, exist_ok=True)
                for name, txt in (
                    ("gateway", gw_delta),
                    ("tts", tts_delta),
                    ("asr", asr_delta),
                    ("llm", llm_delta),
                ):
                    with open(os.path.join(clog_dir, f"{cid}.{name}.log"), "w", encoding="utf-8") as fh:
                        fh.write(txt)
                try:
                    with open(out_json, "r", encoding="utf-8") as fh:
                        prow = json.load(fh)
                except Exception as exc:
                    prow = {
                        "error": f"missing_or_bad_probe_json:{type(exc).__name__}:{exc}",
                        "probe_rc": rc,
                        "probe_stderr_tail": stderr[-1000:],
                    }
                prow["probe_rc"] = rc
                prow["probe_stdout_tail"] = stdout[-800:]
                if stderr.strip():
                    prow["probe_stderr_tail"] = stderr[-800:]
                logs_parsed = parse_case_logs(gw_delta, tts_delta, asr_delta, llm_delta)
                if kind == "bargein":
                    pcm_file = None
                    prow = enrich_bargein_row(prow, case, pcm_dir, int(cfg["PORT_ASR"]))
                else:
                    pcm_file = prow.get("pcm_file")
                    prow = enrich_turn_row(prow, case, pcm_file, int(cfg["PORT_ASR"]))
                    if int(logs_parsed.get("gw_turn_end_count") or 0) > 1:
                        prow["false_cut"] = True
                    if int(logs_parsed.get("gw_turn_end_count") or 0) > 1:
                        prow["false_cut_by_log_turns"] = int(logs_parsed["gw_turn_end_count"])
                prow["logs"] = logs_parsed
                # case metadata
                prow["case_id"] = cid
                prow["variant"] = vid
                prow["kind"] = kind
                prow["category"] = case.get("category")
                prow["subcategory"] = case.get("subcategory")
                prow["notes"] = case.get("notes")
                prow["expected_endpoint_class"] = case.get("expected_endpoint_class")
                prow["expected_fail_kind"] = case.get("expected_fail_kind")
                prow["expected_trigger_hint"] = case.get("trigger_hint")
                prow["source"] = case.get("source") or case.get("query_source")
                prow["wav_sha256"] = case.get("wav_sha256") or case.get("query_wav_sha256")
                prow["case_wall_s"] = case_wall_s
                prow["ts"] = utc_now()
                # internal _ fields / huge events cleanup?
                write_json(out_json, prow)
                with open(metrics_path, "a", encoding="utf-8") as fh:
                    # store row without duplicated giant event logs? keep all for analysis
                    slim = dict(prow)
                    fh.write(json.dumps(slim, ensure_ascii=False) + "\n")
                rows.append(prow)
                var_info["cases"].append(cid)
                brief = (
                    f"done {cid} wall={case_wall_s}s "
                    + (
                        f"asr={prow.get('asr_text')!r} trig={prow.get('trigger')} cer={prow.get('asr_cer_norm')} err={prow.get('error') or '-'}"
                        if kind != "bargein"
                        else f"trig_status={prow.get('trigger_status')} barge={prow.get('barge_in_count')} reasons={prow.get('barge_reasons')} new_final={prow.get('new_turn_final')} fu_asr={((prow.get('followup') or {}).get('asr_text'))!r} err={prow.get('error') or '-'}"
                    )
                )
                log(brief)
                # small settle between cases
                time.sleep(0.25)

            # snapshot full logs at end of variant
            full_dir = os.path.join(run_dir, "logs", "full", vid)
            os.makedirs(full_dir, exist_ok=True)
            for svc in ("gateway", "tts", "asr", "llm"):
                p = os.path.join(stack_run_dir, "logs", f"{svc}.log")
                if os.path.isfile(p):
                    try:
                        shutil.copy2(p, os.path.join(full_dir, f"{svc}.log"))
                    except Exception:
                        pass
            var_info["finished_ts"] = utc_now()
            run_summary["variant_runs"][vid] = var_info
            log(f"variant {vid} finished ({len(var_info['cases'])} cases)")

    except Exception as exc:
        msg = f"runner_exception: {type(exc).__name__}:{exc}"
        log(msg)
        run_summary["errors"].append(msg)
    finally:
        sysmon.stop()
        cleanup_res = cleanup_and_verify(run_dir, marker_path, stack_run_dir, cm, marker_obj)
        log(f"cleanup: {json.dumps(cleanup_res, ensure_ascii=False)[:800]}")

    # summary aggregation
    run_summary["finished_ts"] = utc_now()
    run_summary["total_wall_s"] = round(time.perf_counter() - t_all0, 2)
    run_summary["n_rows"] = len(rows)
    run_summary["cleanup"] = cleanup_res

    # load sysmon
    sys_rows = []
    try:
        with open(sysmon_path, "r", encoding="utf-8") as fh:
            for ln in fh:
                if ln.strip():
                    sys_rows.append(json.loads(ln))
    except Exception:
        pass
    sysm: Dict[str, Any] = {"samples": len(sys_rows)}
    if sys_rows:
        def vals(k: str) -> List[float]:
            return [float(r[k]) for r in sys_rows if isinstance(r.get(k), (int, float))]

        ma = vals("mem_available_kb")
        sw = vals("swap_used_kb")
        gf = vals("gpu_cur_freq_min")
        gfx = vals("gpu_cur_freq_max")
        if ma:
            sysm["mem_available_kb_min"] = min(ma)
            sysm["mem_available_mib_min"] = round(min(ma) / 1024.0, 1)
            sysm["mem_available_mib_mean"] = round(sum(ma) / len(ma) / 1024.0, 1)
        if sw:
            sysm["swap_used_kb_first"] = sw[0]
            sysm["swap_used_kb_last"] = sw[-1]
            sysm["swap_used_kb_max"] = max(sw)
            sysm["swap_growth_kb"] = max(sw) - sw[0]
        if gf:
            sysm["gpu_freq_mhz_min"] = min(gf)
            sysm["gpu_freq_mhz_p50"] = sorted(gf)[len(gf) // 2]
            sysm["gpu_freq_mhz_max"] = max(gfx or gf)
        rss_max: Dict[str, int] = {}
        for r in sys_rows:
            for svc, v in (r.get("rss_kb") or {}).items():
                if isinstance(v, (int, float)):
                    rss_max[svc] = max(rss_max.get(svc, 0), int(v))
        sysm["rss_kb_max"] = rss_max
        sysm["gpu_freq_paths"] = (sys_rows[0].get("gpu_freq_paths") or {})
    run_summary["sysmon"] = sysm

    # aggregates per variant + kind/category
    agg: Dict[str, Any] = {}
    for vid in variants_sel:
        vrows = [r for r in rows if r.get("variant") == vid]
        trows = [r for r in vrows if r.get("kind") != "bargein"]
        brows = [r for r in vrows if r.get("kind") == "bargein"]
        va: Dict[str, Any] = {"n_cases": len(vrows), "n_turn": len(trows), "n_bargein": len(brows)}
        if trows:
            va["turn"] = {
                "n": len(trows),
                "asr_exact_norm": sum(1 for r in trows if r.get("asr_exact_norm")),
                "asr_exact_raw": sum(1 for r in trows if r.get("asr_exact_raw")),
                "cer_norm_mean": round(
                    sum(float(r.get("asr_cer_norm") or 0) for r in trows) / max(1, len(trows)), 4
                ),
                "cer_norm_max": max((float(r.get("asr_cer_norm") or 0) for r in trows), default=None),
                "false_cut_count": sum(1 for r in trows if r.get("false_cut")),
                "false_cut_cases": [r.get("case_id") for r in trows if r.get("false_cut")],
                "no_llm_reply_count": sum(1 for r in trows if r.get("no_llm_reply")),
                "error_count": sum(1 for r in trows if r.get("error") or r.get("errors")),
                "trigger_counts": {},
                "ttfa_ms": pcts([r.get("client_ttfa_ms") for r in trows if r.get("client_ttfa_ms") is not None]),
                "total_underrun_ms": pcts([r.get("total_underrun_ms") for r in trows]),
                "max_gap_ms": pcts([r.get("max_gap_ms") for r in trows]),
                "replay_min_margin_ms": pcts([
                    (r.get("replay") or {}).get("min_arrival_margin_ms")
                    for r in trows
                    if (r.get("replay") or {}).get("min_arrival_margin_ms") is not None
                ]),
                "replay_strict_pass": sum(
                    1
                    for r in trows
                    if (r.get("replay") or {}).get("min_arrival_margin_ms") is not None
                    and float((r.get("replay") or {}).get("min_arrival_margin_ms")) >= 0.0
                ),
                "replay_strict_eval": sum(
                    1 for r in trows if (r.get("replay") or {}).get("min_arrival_margin_ms") is not None
                ),
                "clause_mismatch_gt50": sum(
                    1
                    for r in trows
                    if abs(float(r.get("clause_audio_mismatch_ms") or 0.0)) > 50.0
                ),
                "gw_retry_total": sum(int((r.get("logs") or {}).get("gw_retry_count") or 0) for r in trows),
                "gw_tail_cut_total": sum(int((r.get("logs") or {}).get("gw_tail_cut_count") or 0) for r in trows),
                "gw_tts_idle_timeout_total": sum(int((r.get("logs") or {}).get("gw_tts_idle_timeout_count") or 0) for r in trows),
                "tts_no_eos_total": sum(int((r.get("logs") or {}).get("tts_no_eos_warnings") or 0) for r in trows),
                "logs_error_total": sum(int((r.get("logs") or {}).get("logs_total_error_count") or 0) for r in trows),
                "roundtrip_n": sum(1 for r in trows if r.get("roundtrip_asr_text") is not None and not r.get("roundtrip_error")),
                "roundtrip_cer_norm_mean": round(
                    sum(float(r.get("roundtrip_cer_norm") or 0) for r in trows if r.get("roundtrip_cer_norm") is not None)
                    / max(1, sum(1 for r in trows if r.get("roundtrip_cer_norm") is not None)),
                    4,
                ),
                "roundtrip_cer_norm_max": max(
                    (float(r.get("roundtrip_cer_norm") or 0) for r in trows if r.get("roundtrip_cer_norm") is not None),
                    default=None,
                ),
                "roundtrip_error_count": sum(1 for r in trows if r.get("roundtrip_error")),
                "out_peak_dbfs_max": max(
                    (float((r.get("out_audio") or {}).get("peak_dbfs") or -999) for r in trows),
                    default=None,
                ),
                "out_clip_frac_max": max(
                    (float((r.get("out_audio") or {}).get("clip_frac") or 0) for r in trows),
                    default=None,
                ),
                "out_silence_ratio_mean": round(
                    sum(float((r.get("out_audio") or {}).get("silence_ratio") or 0) for r in trows) / max(1, len(trows)),
                    4,
                ),
            }
            tc: Dict[str, int] = {}
            for r in trows:
                t = str(r.get("trigger") or "").split("(")[0]
                tc[t] = tc.get(t, 0) + 1
            va["turn"]["trigger_counts"] = tc
            # by category
            cats: Dict[str, Any] = {}
            for r in trows:
                cat = str(r.get("category") or "unknown")
                c = cats.setdefault(
                    cat,
                    {
                        "n": 0,
                        "asr_exact_norm": 0,
                        "cer_norm_sum": 0.0,
                        "false_cut": 0,
                        "no_llm_reply": 0,
                        "error": 0,
                        "ttfa_sum": 0.0,
                        "ttfa_n": 0,
                        "underrun_sum": 0.0,
                        "retry_sum": 0,
                        "replay_strict_pass": 0,
                        "replay_strict_eval": 0,
                        "roundtrip_cer_sum": 0.0,
                        "roundtrip_n": 0,
                    },
                )
                c["n"] += 1
                c["asr_exact_norm"] += 1 if r.get("asr_exact_norm") else 0
                c["cer_norm_sum"] += float(r.get("asr_cer_norm") or 0)
                c["false_cut"] += 1 if r.get("false_cut") else 0
                c["no_llm_reply"] += 1 if r.get("no_llm_reply") else 0
                c["error"] += 1 if (r.get("error") or r.get("errors")) else 0
                if r.get("client_ttfa_ms") is not None:
                    c["ttfa_sum"] += float(r["client_ttfa_ms"])
                    c["ttfa_n"] += 1
                c["underrun_sum"] += float(r.get("total_underrun_ms") or 0)
                c["retry_sum"] += int((r.get("logs") or {}).get("gw_retry_count") or 0)
                rep = r.get("replay") or {}
                if rep.get("min_arrival_margin_ms") is not None:
                    c["replay_strict_eval"] += 1
                    c["replay_strict_pass"] += 1 if float(rep["min_arrival_margin_ms"]) >= 0 else 0
                if r.get("roundtrip_cer_norm") is not None:
                    c["roundtrip_cer_sum"] += float(r["roundtrip_cer_norm"])
                    c["roundtrip_n"] += 1
            for cat, c in cats.items():
                c["cer_norm_mean"] = round(c["cer_norm_sum"] / max(1, c["n"]), 4)
                c["ttfa_mean"] = round(c["ttfa_sum"] / c["ttfa_n"], 1) if c["ttfa_n"] else None
                c["underrun_mean"] = round(c["underrun_sum"] / max(1, c["n"]), 1)
                c["roundtrip_cer_mean"] = (
                    round(c["roundtrip_cer_sum"] / c["roundtrip_n"], 4) if c["roundtrip_n"] else None
                )
            va["turn"]["by_category"] = cats
        if brows:
            va["bargein"] = {
                "n": len(brows),
                "cases": [
                    {
                        "case_id": r.get("case_id"),
                        "subcategory": r.get("subcategory"),
                        "injection_type": r.get("injection_type"),
                        "trigger_event": r.get("trigger_event"),
                        "trigger_status": r.get("trigger_status"),
                        "barge_during_active": r.get("barge_during_active"),
                        "barge_in_count": r.get("barge_in_count"),
                        "barge_reasons": r.get("barge_reasons"),
                        "barge_first_reason": r.get("barge_first_reason"),
                        "barge_stop_latency_from_trigger_ms": r.get("barge_stop_latency_from_trigger_ms"),
                        "barge_stop_latency_from_inj_start_ms": r.get("barge_stop_latency_from_inj_start_ms"),
                        "barge_stop_latency_from_inj_onset_ms": r.get("barge_stop_latency_from_inj_onset_ms"),
                        "audio_stop_latency_from_trigger_ms": r.get("audio_stop_latency_from_trigger_ms"),
                        "stale_old_epoch_chunks_after_barge_event": r.get("stale_old_epoch_chunks_after_barge_event"),
                        "stale_old_epoch_bytes_after_barge_event": r.get("stale_old_epoch_bytes_after_barge_event"),
                        "old_turn_uninterrupted_final": r.get("old_turn_uninterrupted_final"),
                        "new_turn_final": r.get("new_turn_final"),
                        "new_turn_llm_chars": len(r.get("new_turn_llm_text") or ""),
                        "inject_asr_text": r.get("inject_asr_text"),
                        "inject_asr_exact_norm": r.get("inject_asr_exact_norm"),
                        "followup": {
                            "asr_text": (r.get("followup") or {}).get("asr_text"),
                            "asr_exact_norm": (r.get("followup") or {}).get("followup_asr_exact_norm"),
                            "llm_chars": len((r.get("followup") or {}).get("llm_text") or ""),
                            "ttfa_ms": (r.get("followup") or {}).get("client_ttfa_ms"),
                            "error": (r.get("followup") or {}).get("error"),
                            "context_has_story_ref": (r.get("followup") or {}).get("context_has_story_ref"),
                        },
                        "errors": r.get("errors") or r.get("errors_all"),
                    }
                    for r in brows
                ],
                "gw_retry_total": sum(int((r.get("logs") or {}).get("gw_retry_count") or 0) for r in brows),
                "gw_tail_cut_total": sum(int((r.get("logs") or {}).get("gw_tail_cut_count") or 0) for r in brows),
                "gw_tts_idle_timeout_total": sum(int((r.get("logs") or {}).get("gw_tts_idle_timeout_count") or 0) for r in brows),
                "logs_error_total": sum(int((r.get("logs") or {}).get("logs_total_error_count") or 0) for r in brows),
                "error_count": sum(1 for r in brows if r.get("error")),
            }
        agg[vid] = va
    run_summary["aggregates"] = agg

    # honest gate-style summary (not all gates expected to pass)
    gate_failures: List[str] = []
    for vid, va in agg.items():
        t = va.get("turn") or {}
        if t:
            if t.get("logs_error_total"):
                gate_failures.append(f"{vid}:logs_error_total={t['logs_error_total']}")
            if t.get("false_cut_count"):
                gate_failures.append(f"{vid}:false_cut_cases={t['false_cut_count']}")
            if t.get("asr_exact_norm", 0) < t.get("n", 0):
                gate_failures.append(
                    f"{vid}:asr_exact_norm={t.get('asr_exact_norm')}/{t.get('n')}"
                )
            if t.get("replay_strict_pass", 0) < t.get("replay_strict_eval", 0):
                gate_failures.append(
                    f"{vid}:replay_strict_pass={t.get('replay_strict_pass')}/{t.get('replay_strict_eval')}"
                )
            if t.get("gw_retry_total"):
                gate_failures.append(f"{vid}:gw_retry_total={t['gw_retry_total']}")
    run_summary["gate_failures_nonblocking"] = gate_failures
    if run_summary["errors"]:
        gate_failures.insert(0, f"runner_errors={run_summary['errors']}")
    run_summary["overall_pass"] = bool(
        not run_summary["errors"]
        and cleanup_res.get("marker_removed")
        and cleanup_res.get("ports_all_free")
        and not gate_failures
    )
    write_json(os.path.join(run_dir, "summary.json"), run_summary)
    log(
        f"finished rows={len(rows)} wall={run_summary['total_wall_s']}s "
        f"marker_removed={cleanup_res.get('marker_removed')} "
        f"ports_free={cleanup_res.get('ports_all_free')} "
        f"errors={len(run_summary['errors'])}"
    )
    return 0 if not run_summary["errors"] and cleanup_res.get("marker_removed") else 1


if __name__ == "__main__":
    sys.exit(main())
