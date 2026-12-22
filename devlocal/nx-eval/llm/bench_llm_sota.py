#!/usr/bin/env python3
"""Single-model SOTA benchmark & 12-turn greedy parity gate for MiniCPM5-2B-int8 on Orin NX.

Compares serially:
  1. baseline_bf16          (builds/kv/utf8/apxinf-llm-server, BF16 lm_head)
  2. sota_bf16_fused_in     (llm_sota, FUSED_IN_QUANT=1, BF16 lm_head)
  3. sota_w8a16             (llm_sota, LM_HEAD_INT8=w8a16)
  4. sota_w8a16_fused_in    (llm_sota, LM_HEAD_INT8=w8a16, FUSED_IN_QUANT=1)
  5. sota_w8a8              (llm_sota, LM_HEAD_INT8=w8a8, ablation)

Measures:
  - Exact 12-turn Feishu multi-turn greedy text & token-ID parity vs baseline.
  - Cold vs KV-hit TTFT (ISL = 64, 128, 256, 512).
  - Steady-state decode TPOT (ms/tok, tok/s) at 64 generated tokens.
  - Server VmHWM (MiB) & MemAvail delta.
  - MBU % against Orin NX theoretical pin-level peak 102.4 GB/s.
"""
import http.client
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path("/home/wwxq/apxopt/results/nx_eval_953de4")
MODEL_DIR = "/home/wwxq/models/MiniCPM5-2B-int8"
BASE_BIN = str(ROOT / "builds/kv/utf8/apxinf-llm-server")
SOTA_BIN = str(ROOT / "builds/llm_sota/apxinf-llm-server")
OUT_DIR = Path(os.environ.get("RUN_DIR", str(ROOT / "runs/sota_llm")))
PORT = 18482

ORIN_NX_PEAK_BW_GBS = 102.4
# MiniCPM5-2B-int8 bytes/token (42 W8A8 layers + embed/norms + lm_head)
BYTES_PER_TOK_BF16_HEAD = 2.5201  # GB
BYTES_PER_TOK_I8_HEAD = 2.5201 - 0.53477 + 0.26791  # 2.2532 GB (saves 254.5 MiB)

SYSTEM_PROMPT = "你是一个简洁友好的语音助手，请用简短自然的中文回答，不要使用Markdown格式。"

FEISHU_12_USER = [
    "今天天气怎么样？适合去公园吗？",
    "给我推荐一本好书吧。",
    "一加一等于几？",
    "杭州有什么好玩的地方？",
    "怎么才能睡个好觉？",
    "讲个简短有趣的小故事。",
    "你是什么模型？",
    "帮我猜个谜语吧。",
    "怎么快速学好英语？",
    "我周末应该干嘛？",
    "今天适合去公园散步吗？",
    "谢谢你的帮助！",
]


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
            time.sleep(0.3)
    return False


def get_vmhwm_mib(pid: int) -> float:
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmHWM:"):
                return int(line.split()[1]) / 1024.0
    except Exception:
        pass
    return 0.0


def chat_sse(port, messages, max_tokens=64, *, kv_session_id=None, kv_turn=None, kv_reset=False):
    payload = {
        "model": "MiniCPM5-2B",
        "messages": messages,
        "temperature": 0.0,
        "max_tokens": max_tokens,
        "enable_thinking": False,
        "stream": True,
    }
    if kv_session_id is not None:
        payload["kv_session_id"] = kv_session_id
        payload["kv_turn"] = kv_turn
        payload["kv_reset"] = bool(kv_reset)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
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
    t_first = None
    t_last = None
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
            usage = obj["usage"]
        for ch in obj.get("choices") or []:
            delta = (ch.get("delta") or {}).get("content") or ""
            if delta:
                now = time.perf_counter()
                if ttft is None:
                    ttft = (now - t0) * 1000.0
                    t_first = now
                t_last = now
                chunks.append(delta)
    total_ms = (time.perf_counter() - t0) * 1000.0
    c.close()
    comp = usage.get("completion_tokens") or len(chunks)
    gen_ms = ((t_last - t_first) * 1000.0) if (t_first and t_last and comp > 1) else None
    tpot_ms = (gen_ms / (comp - 1)) if (gen_ms is not None and comp > 1) else None
    return {
        "text": "".join(chunks),
        "ttft_ms": round(ttft, 2) if ttft is not None else None,
        "total_ms": round(total_ms, 2),
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": comp,
        "tpot_ms": round(tpot_ms, 3) if tpot_ms is not None else None,
        "tok_s": round(1000.0 / tpot_ms, 2) if tpot_ms else None,
        "kv_hit": usage.get("kv_hit"),
        "kv_cached_tokens": usage.get("kv_cached_tokens"),
        "token_ids": usage.get("kv_token_ids"),
    }


def make_prompt_for_target_len(target_chars: int):
    filler = "这是一段用于测试长上下文预填充和增量缓存命中延迟的中文参考文本。"
    text = (filler * ((target_chars // len(filler)) + 1))[:target_chars]
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": text + " 请用一句话总结。"},
    ]


def run_config(label, bin_path, extra_env, bytes_per_tok):
    env = os.environ.copy()
    env.update({
        "APXINF_LLM_KV_REUSE": "1",
        "APXINF_LLM_KV_PROMPT_ONLY": "1",
        "APXINF_LLM_KV_DEBUG": "1",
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
    log_path = OUT_DIR / f"{label}.log"
    cmd = [bin_path, "--model", MODEL_DIR, "--host", "127.0.0.1", "--port", str(PORT), "--precision", "w8a8"]
    print(f"=== Running {label} ===", flush=True)
    with log_path.open("w", encoding="utf-8") as lf:
        proc = subprocess.Popen(cmd, env=env, stdout=lf, stderr=subprocess.STDOUT)
        try:
            t_start = time.perf_counter()
            if not wait_health(PORT, 120):
                raise RuntimeError(f"{label} failed to start; see {log_path}")
            load_s = round(time.perf_counter() - t_start, 2)

            # Warmup
            chat_sse(PORT, [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": "你好"}], max_tokens=16)

            # 1. Feishu 12-turn multi-turn conversation (exact E2E KV session pattern)
            msgs = [{"role": "system", "content": SYSTEM_PROMPT}]
            turns = []
            for i, u in enumerate(FEISHU_12_USER):
                msgs.append({"role": "user", "content": u})
                r = chat_sse(
                    PORT,
                    msgs,
                    max_tokens=96,
                    kv_session_id=f"sota-{label}",
                    kv_turn=i + 1,
                    kv_reset=(i == 0),
                )
                r["turn"] = i
                turns.append(r)
                msgs.append({"role": "assistant", "content": r["text"]})

            # 2. Steady-state decode throughput (3 repeats, max_tokens=64)
            tpots = []
            tok_ss = []
            for p_idx in range(3):
                r = chat_sse(PORT, [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": f"请用三句话介绍春天的景色，第{p_idx+1}次回答。"},
                ], max_tokens=64)
                if r["tpot_ms"] is not None:
                    tpots.append(r["tpot_ms"])
                    tok_ss.append(r["tok_s"])

            # 3. Context sweep (ISL ~64, 128, 256, 512 tokens: cold vs true KV-hit followup)
            isl_sweep = []
            for n_chars in [90, 210, 460, 960]:
                sid = f"isl-{label}-{n_chars}"
                m = make_prompt_for_target_len(n_chars)
                r_cold = chat_sse(PORT, m, max_tokens=16, kv_session_id=sid, kv_turn=1, kv_reset=True)
                m2 = [*m, {"role": "assistant", "content": r_cold["text"]}, {"role": "user", "content": "请继续补充一点。"}]
                r_hit = chat_sse(PORT, m2, max_tokens=16, kv_session_id=sid, kv_turn=2, kv_reset=False)
                isl_sweep.append({
                    "target_chars": n_chars,
                    "prompt_tokens": r_cold["prompt_tokens"],
                    "cold_ttft_ms": r_cold["ttft_ms"],
                    "hit_ttft_ms": r_hit["ttft_ms"],
                    "kv_hit": r_hit["kv_hit"],
                    "kv_cached_tokens": r_hit["kv_cached_tokens"],
                    "tpot_ms": r_cold["tpot_ms"],
                })

            vmhwm = round(get_vmhwm_mib(proc.pid), 1)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)

    tpot_med = round(statistics.median(tpots), 3) if tpots else None
    bw_gbs = round(bytes_per_tok / (tpot_med / 1000.0), 2) if tpot_med else None
    mbu = round(bw_gbs / ORIN_NX_PEAK_BW_GBS * 100.0, 1) if bw_gbs else None
    kv_hits = [t for t in turns[1:] if t["kv_hit"]]
    ttft_kv = [t["ttft_ms"] for t in turns[1:] if t["kv_hit"] and t["ttft_ms"] is not None]
    assert len(kv_hits) == len(turns) - 1, f"{label}: expected {len(turns)-1} KV hits, got {len(kv_hits)}"

    res = {
        "label": label,
        "load_s": load_s,
        "vmhwm_mib": vmhwm,
        "kv_hit_rate": f"{len(kv_hits)}/{len(turns)-1}",
        "turn0_cold_ttft_ms": turns[0]["ttft_ms"],
        "turns1_11_ttft_mean_ms": round(sum(ttft_kv) / len(ttft_kv), 2) if ttft_kv else None,
        "decode_tpot_med_ms": tpot_med,
        "decode_tok_s": round(1000.0 / tpot_med, 2) if tpot_med else None,
        "bytes_per_tok_gb": round(bytes_per_tok, 4),
        "decode_bw_gbs": bw_gbs,
        "decode_mbu_pct_102p4": mbu,
        "isl_sweep": isl_sweep,
        "turns": turns,
    }
    (OUT_DIR / f"{label}.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    return res


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    configs = [
        ("baseline_bf16", BASE_BIN, {}, BYTES_PER_TOK_BF16_HEAD),
        ("sota_bf16_fused_in", SOTA_BIN, {"APXINF_MINICPM5_FUSED_IN_QUANT": "1"}, BYTES_PER_TOK_BF16_HEAD),
        ("sota_w8a16", SOTA_BIN, {"APXINF_MINICPM5_LM_HEAD_INT8": "w8a16"}, BYTES_PER_TOK_I8_HEAD),
        ("sota_w8a16_fused_in", SOTA_BIN, {"APXINF_MINICPM5_LM_HEAD_INT8": "w8a16", "APXINF_MINICPM5_FUSED_IN_QUANT": "1"}, BYTES_PER_TOK_I8_HEAD),
        ("sota_w8a8", SOTA_BIN, {"APXINF_MINICPM5_LM_HEAD_INT8": "w8a8"}, BYTES_PER_TOK_I8_HEAD),
    ]
    results = {}
    for label, bpath, env, bpt in configs:
        results[label] = run_config(label, bpath, env, bpt)

    base = results["baseline_bf16"]
    summary = {}
    for label, data in results.items():
        exact_txt = sum(1 for bt, ct in zip(base["turns"], data["turns"]) if bt["text"] == ct["text"])
        exact_tok = sum(1 for bt, ct in zip(base["turns"], data["turns"]) if bt["token_ids"] == ct["token_ids"] and bt["token_ids"] is not None)
        summary[label] = {
            "parity_exact_text": f"{exact_txt}/12",
            "parity_exact_tok": f"{exact_tok}/12",
            "kv_hit_rate": data["kv_hit_rate"],
            "load_s": data["load_s"],
            "vmhwm_mib": data["vmhwm_mib"],
            "turn0_cold_ttft_ms": data["turn0_cold_ttft_ms"],
            "turns1_11_ttft_mean_ms": data["turns1_11_ttft_mean_ms"],
            "decode_tpot_med_ms": data["decode_tpot_med_ms"],
            "decode_tok_s": data["decode_tok_s"],
            "decode_bw_gbs": data["decode_bw_gbs"],
            "decode_mbu_pct_102p4": data["decode_mbu_pct_102p4"],
            "isl_sweep": data["isl_sweep"],
        }
    (OUT_DIR / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
