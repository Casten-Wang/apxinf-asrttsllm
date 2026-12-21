#!/usr/bin/env python3
"""ASR + objective audio quality evaluation for Qwen3-TTS PCM probes on Orin1."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import time
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

SO = "/home/wwxq/.nx16g/asr06cb"
PYROOT = "/home/wwxq/Projects/users/wangchaofan/apxinf-asr-thor/pr219-sota/python/apxinf"
for p in (SO, PYROOT):
    if p and p not in sys.path:
        sys.path.insert(0, p)

TEXTS = {
    "h_story01": "傍晚，守塔人照例擦亮了玻璃，等到浓雾渐渐散去，他才发现最后一艘渔船已经悄悄靠岸了。",
    "h_entity01": "重庆的嘉陵江大桥上亮起了路灯。",
    "h_daily02": "你能帮我把晾干的毛巾收进来吗？",
    "h_story02": "奶奶每年都会把桂花晒干，装进带盖的瓷罐，等到冬天包汤圆的时候，再取出一小勺拌进馅里。",
    "h_pause02": "柜子里有三样东西：一把尺子、一卷胶带，还有一枚纽扣。",
    "h_story03": "那只小刺猬在篱笆旁转了好几圈，终于从落叶底下钻了过去，背上还挂着半片金黄的枫叶。",
    "h_pause03": "“谁把伞拿走了？”妹妹问。“是我！”哥哥从楼上探出头来。",
    "h_pause04": "听，雨停了……屋檐下还有水滴落下来的声音。",
    "h_neg04": "除了标着红点的那盒，其余的都不用冷藏。",
    "h_num02": "末班渡轮将在 18:42 离港。",
    "h_short03": "慢点！",
    "f_q00": "请问今天适合去公园散步吗？",
    "f_q01": "给我推荐一本适合睡前读的书。",
    "f_q02": "一加一等于几？",
    "f_q03": "杭州有什么好玩的地方？",
    "f_q04": "怎么才能睡个好觉？",
    "f_q05": "讲一个很短的笑话吧。",
    "f_q06": "用一句话介绍一下你自己。",
    "f_q07": "夏天吃什么水果比较好？",
    "f_q08": "学习英语有什么好方法？",
    "f_q09": "周末在家可以做些什么？",
    "f_q10": "刚才我问的第一个问题是什么？",
    "f_q11": "谢谢你，再见。",
    "s_baoqian": "抱歉",
    "s_baoqian_c": "抱歉，",
    "s_haode_c": "好的，",
    "s_wufa": "我无法获取",
    "s_tianqi": "今天天气不错。",
}


def norm(s: str) -> str:
    s = s.strip().lower()
    s = re.sub(r"[\s，。？！、：；,.?!:;\"'“”‘’（）()…\-—~·《》<>【】\[\]]+", "", s)
    return s


def edit_distance(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def load_pcm(path: Path):
    raw = path.read_bytes()
    x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    return raw, x


def metrics(x: np.ndarray) -> dict:
    n = int(x.size)
    if n == 0:
        return {"audio_ms": 0.0, "active5_ms": 0, "active_ratio": 0.0, "peak": 0, "rms_db": None,
                "clip_frac": 0.0, "dc": 0.0, "lead5_ms": None, "trail5_ms": None, "max_internal_silence_ms": None}
    win = 120
    w = x[: n // win * win].reshape(-1, win)
    rms = np.sqrt(np.mean(w * w, axis=1))
    hits = np.flatnonzero(rms > 0.010)
    active = int(len(hits) * 5)
    rms_all = float(np.sqrt(np.mean(x * x)))
    peak = float(np.max(np.abs(x)))
    clip = float(np.mean(np.abs(x) >= 0.999))
    dc = float(np.mean(x))
    lead = int(hits[0] * 5) if hits.size else None
    trail = int((len(rms) - 1 - hits[-1]) * 5) if hits.size else None
    max_gap = 0
    if hits.size >= 2:
        gaps = np.diff(hits) - 1
        max_gap = int(gaps.max() * 5) if gaps.size else 0
    return {
        "audio_ms": round(n * 1000.0 / 24000.0, 1),
        "active5_ms": active,
        "active_ratio": round(active / max(1, n * 1000.0 / 24000.0), 3),
        "peak": round(peak, 4),
        "rms_db": round(20 * math.log10(max(rms_all, 1e-9)), 2),
        "clip_frac": round(clip, 6),
        "dc": round(dc, 6),
        "lead5_ms": lead,
        "trail5_ms": trail,
        "max_internal_silence_ms": max_gap,
    }


def env_rms(x: np.ndarray, win: int = 240) -> np.ndarray:
    if x.size < win:
        return np.zeros(0, dtype=np.float32)
    w = x[: x.size // win * win].reshape(-1, win)
    return np.sqrt(np.mean(w * w, axis=1))


def pair_compare(xi: np.ndarray, xb: np.ndarray) -> dict:
    ei, eb = env_rms(xi), env_rms(xb)
    out = {"dur_diff_ms": round((xi.size - xb.size) * 1000.0 / 24000.0, 1)}
    n0 = min(ei.size, eb.size)
    if n0 >= 2:
        a = ei[:n0] - ei[:n0].mean()
        b = eb[:n0] - eb[:n0].mean()
        den = np.linalg.norm(a) * np.linalg.norm(b)
        out["env_corr_zero"] = round(float(np.dot(a, b) / den), 4) if den > 0 else 0.0
        # best lag +/-1s requiring half overlap
        max_lag = min(100, max(0, n0 // 2))
        min_overlap = max(10, int(math.ceil(0.5 * n0)))
        best_c, best_l = -2.0, 0
        aa = ei - ei.mean()
        bb = eb - eb.mean()
        for lag in range(-max_lag, max_lag + 1):
            if lag >= 0:
                u, v = aa[lag:], bb
            else:
                u, v = aa, bb[-lag:]
            m = min(u.size, v.size)
            if m < min_overlap:
                continue
            u, v = u[:m], v[:m]
            d = np.linalg.norm(u) * np.linalg.norm(v)
            c = float(np.dot(u, v) / d) if d > 0 else 0.0
            if c > best_c:
                best_c, best_l = c, lag
        out["env_corr_best"] = round(best_c, 4) if best_c > -2.0 else None
        out["env_lag_ms"] = best_l * 10 if best_c > -2.0 else None
    else:
        out["env_corr_zero"] = 0.0
        out["env_corr_best"] = None
        out["env_lag_ms"] = None
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", required=True, help="comma list tag=json_path; pcm dir is <json_dir>/<tag>_pcm")
    ap.add_argument("--ref", default="bf16_sample")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--asr-model", default="/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-1.7B-apxinf")
    ap.add_argument("--tokenizer", default="/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-1.7B-hf")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    from apxinf.policies.impls.qwen3_asr import Qwen3AsrPolicy

    t0 = time.perf_counter()
    pol = Qwen3AsrPolicy.from_pretrained(args.asr_model, language="Chinese", tokenizer_dir=args.tokenizer)
    print(f"[asr] loaded in {time.perf_counter()-t0:.1f}s", flush=True)

    run_specs = []
    for item in args.runs.split(","):
        tag, jp = item.split("=", 1)
        jp = Path(jp)
        run_specs.append((tag, jp, jp.parent / f"{tag}_pcm"))
    data = {}
    for tag, jp, pdir in run_specs:
        rows = json.loads(jp.read_text())["rows"]
        keys = list(rows.keys())
        if args.limit:
            keys = keys[: args.limit]
        data[tag] = {}
        for k in keys:
            p = pdir / f"{k}.pcm"
            if not p.exists():
                print(f"[{tag}] missing {k}", flush=True)
                continue
            raw, x = load_pcm(p)
            x16 = resample_poly(x, 2, 3).astype(np.float32) if x.size else x
            t1 = time.perf_counter()
            try:
                res = pol.transcribe(x16)
                hyp = (res.get("text") or "").strip()
                err = None
            except Exception as e:  # noqa: BLE001
                hyp = ""
                err = repr(e)
            dt = (time.perf_counter() - t1) * 1000.0
            ref = TEXTS[k]
            rn, hn = norm(ref), norm(hyp)
            ed = edit_distance(rn, hn)
            cer = ed / max(1, len(rn))
            row = {
                "text": ref,
                "hyp": hyp,
                "asr_ms": round(dt, 1),
                "asr_error": err,
                "cer": round(cer, 4),
                "edits": ed,
                "ref_chars": len(rn),
                "hyp_chars": len(hn),
                "complete": rows[k].get("complete"),
                "trailer": rows[k].get("trailer"),
                "wall_ms": rows[k].get("wall_ms"),
                "first_chunk_ms": rows[k].get("first_chunk_ms"),
                "sha256": hashlib.sha256(raw).hexdigest()[:16],
                **metrics(x),
            }
            data[tag][k] = row
            print(f"[{tag}] {k:14s} complete={row['complete']} cer={cer:.3f} hyp={hyp}", flush=True)

    # Summary
    summary = {}
    for tag, rows in data.items():
        n = len(rows)
        if n == 0:
            summary[tag] = {"n": 0}
            continue
        complete = sum(1 for r in rows.values() if r["complete"])
        cers = [r["cer"] for r in rows.values()]
        cers_nonnum = [r["cer"] for k, r in rows.items() if k != "h_num02"]
        exact = sum(1 for r in rows.values() if r["cer"] == 0.0)
        active_ratios = [r["active_ratio"] for r in rows.values()]
        summary[tag] = {
            "n": n,
            "complete": complete,
            "asr_errors": sum(1 for r in rows.values() if r["asr_error"]),
            "cer_mean": round(float(np.mean(cers)), 4),
            "cer_median": round(float(np.median(cers)), 4),
            "cer_mean_excl_num": round(float(np.mean(cers_nonnum)), 4) if cers_nonnum else None,
            "exact_text": exact,
            "active_ratio_mean": round(float(np.mean(active_ratios)), 3),
            "audio_ms_mean": round(float(np.mean([r["audio_ms"] for r in rows.values()])), 1),
            "clip_max": max(r["clip_frac"] for r in rows.values()),
            "peak_max": max(r["peak"] for r in rows.values()),
        }

    # Paired vs ref
    ref_rows = data.get(args.ref, {})
    paired = {}
    if ref_rows:
        for tag, rows in data.items():
            if tag == args.ref:
                continue
            pr = {}
            for k, r in rows.items():
                if k not in ref_rows:
                    continue
                rp = run_specs[[s[0] for s in run_specs].index(tag)][2] / f"{k}.pcm"
                bp = run_specs[[s[0] for s in run_specs].index(args.ref)][2] / f"{k}.pcm"
                if not rp.exists() or not bp.exists():
                    continue
                _, xi = load_pcm(rp)
                _, xb = load_pcm(bp)
                c = pair_compare(xi, xb)
                c["cer_int8"] = r["cer"]
                c["cer_ref"] = ref_rows[k]["cer"]
                pr[k] = c
            if pr:
                def agg(field):
                    vals = [v[field] for v in pr.values() if v.get(field) is not None]
                    return round(float(np.mean(vals)), 4) if vals else None
                def amin(field):
                    vals = [v[field] for v in pr.values() if v.get(field) is not None]
                    return round(float(min(vals)), 4) if vals else None
                paired[tag] = {
                    "n": len(pr),
                    "env_corr_zero_mean": agg("env_corr_zero"),
                    "env_corr_best_mean": agg("env_corr_best"),
                    "env_corr_best_min": amin("env_corr_best"),
                    "abs_dur_diff_ms_mean": round(float(np.mean([abs(v["dur_diff_ms"]) for v in pr.values()])), 1),
                    "abs_dur_diff_ms_max": round(float(np.max([abs(v["dur_diff_ms"]) for v in pr.values()])), 1),
                    "rows": pr,
                }

    out = {"summary": summary, "paired_vs_ref": paired, "runs": data}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"summary": summary, "paired": {k: {kk: vv for kk, vv in v.items() if kk != "rows"} for k, v in paired.items()}}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
