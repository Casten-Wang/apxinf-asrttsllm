#!/usr/bin/env python3
"""Exact Joint81 voice-prompt KV-hit & non-cascading parity check for MiniCPM5-2B-int8 on NX.

Uses DEFAULT_SYSTEM_PROMPT, enable_thinking=False, kv_session_id/kv_turn/kv_reset,
and the exact 12 Feishu ASR transcripts (from sota_asr/asr_sota.json).
Compares:
  - baseline_bf16 (BF16 lm_head)
  - sota_w8a16 (per-vocab-row W8A16 lm_head)
Measures:
  1. Live multi-turn 11/11 KV-hit TTFT (ms), char count, Markdown check, recall check (q10).
  2. Non-cascading fixed-history single-turn parity (feeds baseline_bf16's replies into
     sota_w8a16's history so each turn compares identically on the exact same KV context).
"""
import http.client
import json
import os
import re
import subprocess
import time
import uuid
from pathlib import Path

ROOT = Path("/home/wwxq/apxopt/results/nx_eval_953de4")
MODEL_DIR = "/home/wwxq/models/MiniCPM5-2B-int8"
BASE_BIN = str(ROOT / "builds/kv/utf8/apxinf-llm-server")
SOTA_BIN = str(ROOT / "builds/llm_sota/apxinf-llm-server")
OUT_DIR = Path(os.environ.get("RUN_DIR", str(ROOT / "runs/sota_llm")))
PORT = 18483

DEFAULT_SYSTEM_PROMPT = (
    "你是基于 ApxInf 推理引擎的实时全双工语音助手。请用自然、口语化、简明扼要的中文回答，"
    "不要使用 Markdown 标记、项目符号或过长段落，适合直接朗读。"
)

FEISHU_12 = [
    "请问今天适合去公园散步吗？",
    "给我推荐一本适合睡前读的书。",
    "一加一等于几？",
    "杭州有什么好玩的地方？",
    "怎么才能睡个好觉？",
    "讲一个很短的笑话吧。",
    "用一句话介绍一下你自己。",
    "夏天吃什么水果比较好？",
    "学习英语有什么好方法？",
    "周末在家可以做些什么？",
    "刚才我问的第一个问题是什么？",
    "谢谢你，再见。",
]

MD_RE = re.compile(r"(\*\*|__|^\s*[-*]\s+|^\s*\d+\.\s+|```|^#)", re.M)


def wait_health(port, timeout_s=120):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout_s:
        try:
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
            c.request("GET", "/health")
            r = c.getresponse()
            r.read()
            c.close()
            if r.status == 200:
                return True
        except Exception:
            time.sleep(0.25)
    return False


def chat_sse(port, messages, sid, turn_idx, reset=False, max_tokens=256):
    body = json.dumps({
        "model": "MiniCPM5-2B",
        "messages": messages,
        "temperature": 0.0,
        "seed": 42,
        "max_tokens": max_tokens,
        "enable_thinking": False,
        "stream": True,
        "kv_session_id": sid,
        "kv_turn": turn_idx,
        "kv_reset": reset,
    }, ensure_ascii=False).encode("utf-8")
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=90)
    t0 = time.perf_counter()
    c.request("POST", "/v1/chat/completions", body, {"Content-Type": "application/json"})
    r = c.getresponse()
    if r.status != 200:
        err = r.read(512)
        c.close()
        raise RuntimeError(f"HTTP {r.status}: {err}")
    ttft = None
    chunks = []
    usage = {}
    while True:
        raw = r.readline()
        if not raw:
            break
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            break
        obj = json.loads(data)
        if obj.get("usage"):
            usage.update(obj["usage"])
        for ch in obj.get("choices") or []:
            delta = (ch.get("delta") or {}).get("content") or ""
            if delta:
                if ttft is None:
                    ttft = (time.perf_counter() - t0) * 1000.0
                chunks.append(delta)
    total_ms = (time.perf_counter() - t0) * 1000.0
    c.close()
    text = "".join(chunks)
    return {
        "text": text,
        "chars": len(text),
        "has_md": bool(MD_RE.search(text)),
        "ttft_ms": round(ttft, 2) if ttft is not None else None,
        "total_ms": round(total_ms, 2),
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "decode_tok_s": usage.get("tok_per_s"),
        "kv_hit": bool(usage.get("kv_hit")),
        "kv_cached_tokens": usage.get("kv_cached_tokens"),
        "kv_reason": usage.get("kv_reason"),
    }


def run_server(label, bin_path, extra_env, ref_replies=None):
    env = os.environ.copy()
    env.update({
        "APXINF_LLM_KV_REUSE": "1",
        "APXINF_LLM_KV_PROMPT_ONLY": "1",
        "APXINF_LLM_KV_DEBUG": "0",
        "APXINF_LLM_WARM_BUCKETS": "1",
        "APXINF_MINICPM5_PREFILL_LIVE_BUCKETS": "1",
        "APXINF_MINICPM5_PREFILL_PLAN_CACHE": "1",
        "APXINF_MINICPM5_LM_HEAD_INT8": "0",
        "APXINF_MINICPM5_FUSED_IN_QUANT": "0",
        "MALLOC_MMAP_THRESHOLD_": "131072",
        "MALLOC_TRIM_THRESHOLD_": "131072",
        "MALLOC_ARENA_MAX": "2",
    })
    env.update(extra_env)
    cmd = [bin_path, "--model", MODEL_DIR, "--host", "127.0.0.1", "--port", str(PORT), "--precision", "w8a8"]
    with (OUT_DIR / f"voice_kv_{label}.log").open("w", encoding="utf-8") as lf:
        proc = subprocess.Popen(cmd, env=env, stdout=lf, stderr=subprocess.STDOUT)
        try:
            if not wait_health(PORT, 120):
                raise RuntimeError(f"{label} failed to start")
            # Warmup
            chat_sse(PORT, [{"role": "system", "content": DEFAULT_SYSTEM_PROMPT}, {"role": "user", "content": "你好"}], "warm-" + uuid.uuid4().hex, 1, True, 16)

            # 1. Live multi-turn KV-hit session
            sid = "live-" + uuid.uuid4().hex
            msgs = [{"role": "system", "content": DEFAULT_SYSTEM_PROMPT}]
            live = []
            for i, u in enumerate(FEISHU_12):
                msgs.append({"role": "user", "content": u})
                r = chat_sse(PORT, msgs, sid, i + 1, i == 0, 256)
                r["turn"] = i
                live.append(r)
                msgs.append({"role": "assistant", "content": r["text"]})

            # 2. Non-cascading fixed-history parity (if ref_replies given)
            fixed = []
            if ref_replies is not None:
                sid2 = "fix-" + uuid.uuid4().hex
                msgs2 = [{"role": "system", "content": DEFAULT_SYSTEM_PROMPT}]
                for i, u in enumerate(FEISHU_12):
                    msgs2.append({"role": "user", "content": u})
                    r = chat_sse(PORT, msgs2, sid2, i + 1, i == 0, 256)
                    r["turn"] = i
                    r["exact_match_ref"] = (r["text"] == ref_replies[i])
                    fixed.append(r)
                    msgs2.append({"role": "assistant", "content": ref_replies[i]})
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
    kv_hits = sum(1 for t in live[1:] if t["kv_hit"])
    ttfts_kv = [t["ttft_ms"] for t in live[1:] if t["kv_hit"] and t["ttft_ms"] is not None]
    out = {
        "label": label,
        "kv_hit_rate": f"{kv_hits}/{len(live) - 1}",
        "turn0_cold_ttft_ms": live[0]["ttft_ms"],
        "kv_hit_ttft_mean_ms": round(sum(ttfts_kv) / len(ttfts_kv), 2) if ttfts_kv else None,
        "mean_chars": round(sum(t["chars"] for t in live) / len(live), 2),
        "any_markdown": any(t["has_md"] for t in live),
        "q10_recall_ok": ("公园散步" in live[10]["text"] or "散步" in live[10]["text"]),
        "live": live,
        "fixed_history": fixed,
    }
    if fixed:
        out["fixed_history_exact_match"] = f"{sum(1 for t in fixed if t['exact_match_ref'])}/12"
    return out


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    base = run_server("baseline_bf16", BASE_BIN, {})
    ref_replies = [t["text"] for t in base["live"]]
    w8 = run_server("sota_w8a16", SOTA_BIN, {"APXINF_MINICPM5_LM_HEAD_INT8": "w8a16"}, ref_replies=ref_replies)
    live_eq = sum(1 for a, b in zip(base["live"], w8["live"]) if a["text"] == b["text"])
    summary = {
        "live_exact_match": f"{live_eq}/12",
        "fixed_history_exact_match": w8.get("fixed_history_exact_match"),
        "baseline_bf16": {k: v for k, v in base.items() if k not in ("live", "fixed_history")},
        "sota_w8a16": {k: v for k, v in w8.items() if k not in ("live", "fixed_history")},
    }
    payload = {"summary": summary, "baseline_bf16": base, "sota_w8a16": w8}
    (OUT_DIR / "voice_kv_addendum.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("\n--- REPLIES COMPARISON ---")
    for i in range(12):
        eq = "==" if base["live"][i]["text"] == w8["live"][i]["text"] else "!="
        print(f"q{i:02d} [{eq}] base({base['live'][i]['chars']}c, {base['live'][i]['ttft_ms']}ms): {base['live'][i]['text']}")
        if eq != "==":
            print(f"        w8  ({w8['live'][i]['chars']}c, {w8['live'][i]['ttft_ms']}ms): {w8['live'][i]['text']}")


if __name__ == "__main__":
    main()
