#!/usr/bin/env python3
"""Generate markdown tables for the report from results/analysis/summary.json."""
from __future__ import annotations
import json
import os
import sys

BASE = sys.argv[1] if len(sys.argv) > 1 else "/tmp/nx_edge_20261218/results"
S = json.load(open(os.path.join(BASE, "analysis", "summary.json"), encoding="utf-8"))
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(BASE, "analysis", "tables.md")

lines = []
def w(s=""):
    lines.append(s)

def fmt(v, nd=1):
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return str(v)

def esc(s):
    return (str(s or "").replace("|", "\\|").replace("\n", " "))

# ---- edge rows ----
edge_A = {r["name"]: r for r in (S.get("edge_A") or {}).get("rows", [])}
edge_E = {r["name"]: r for r in (S.get("edge_E") or {}).get("rows", [])}
edge_G = {r["name"]: r for r in (S.get("edge_G") or {}).get("rows", [])}
all_names = list(edge_E.keys()) or list(edge_A.keys())
w("## EDGE_ROWS")
w("| 名称 | 期望 | A gate | A ASR / 终态 | A TTFA | A finals | E gate | E ASR / 终态 | E TTFA | E gap/under ms | E finals | G gate | G ASR | G TTFA | G 触发 |")
w("|---|---|---|---|---:|---:|---|---|---|---:|---:|---|---|---:|---|")
for n in all_names:
    a = edge_A.get(n)
    e = edge_E.get(n)
    g = edge_G.get(n)
    def acell(r):
        if not r:
            return ["—", "—", "—", "—"]
        rec = r
        asr = rec.get("asr_text") or ""
        state = "终态=" + str(rec.get("final_received")) + (" no_turn" if rec.get("no_turn") else "")
        if rec.get("trigger"):
            state += " " + str(rec.get("trigger")).split("(")[0]
        return [str(rec.get("gate_pass")), f"{asr} / {state}", fmt(rec.get("client_ttfa_ms")), str(rec.get("asr_final_count"))]
    ac = acell(a)
    ec = acell(e)
    gc = acell(g)
    e_ex = f"{fmt(e.get('max_gap_ms'))}/{fmt(e.get('max_underrun_ms'))}" if e else "—"
    g_trig = (g or {}).get("trigger") or "—"
    exp = (e or a or {}).get("expected")
    w(f"| {n} | {exp} | " + " | ".join(ac) + " | " + " | ".join(ec[:3]) + f" | {e_ex} | {ec[3]} | " + " | ".join(gc[:3]) + f" | {esc(g_trig)} |")
w()

def agg_line(k, label):
    if k not in S:
        return
    a = S[k]["agg"]
    def p(d, key, sub="p50"):
        return (d.get(key) or {}).get(sub)
    w(f"- **{label}**: n={a['n']}，gate={a['n_gate_pass_recomputed']}/{a['n']}，error={a['n_error']}，final_received={a['n_final_received']}，"
      f"TTFA p50/p90/max={fmt(p(a,'client_ttfa_ms','p50'))}/{fmt(p(a,'client_ttfa_ms','p90'))}/{fmt(p(a,'client_ttfa_ms','max'))} ms，"
      f"max_gap p50/p90/max={fmt(p(a,'max_gap_ms','p50'))}/{fmt(p(a,'max_gap_ms','p90'))}/{fmt(p(a,'max_gap_ms','max'))} ms，"
      f"max_underrun p50/p90/max={fmt(p(a,'max_underrun_ms','p50'))}/{fmt(p(a,'max_underrun_ms','p90'))}/{fmt(p(a,'max_underrun_ms','max'))} ms，"
      f"TTS retry={a['tts_retry_total']}（{a['n_retry_turns']} 轮），tail_cut={a['tts_tail_cut_total']}，ASR CER mean/p50/max={fmt(p(a,'asr_cer','mean'),3)}/{fmt(p(a,'asr_cer','p50'),3)}/{fmt(p(a,'asr_cer','max'),3)}，"
      f"trigger={a.get('trigger_dist')}")
w("## EDGE_AGG")
agg_line("edge_A", "A")
agg_line("edge_E", "E")
if "edge_G" in S:
    agg_line("edge_G", "G subset")
if (S.get("edge_A") or {}).get("scenarios") or (S.get("edge_E") or {}).get("scenarios"):
    w()
    w("## RAPID_SCENARIO")
    for k in ("edge_A", "edge_E", "edge_G"):
        if k in S and S[k].get("scenarios"):
            for sc in S[k]["scenarios"]:
                turns = sc.get("turns") or []
                w(f"- {k} `{sc.get('name')}` gate={sc.get('gate_pass')} " +
                  ", ".join(f"t{t.get('i')}:cer={fmt(t.get('asr_cer'),3)} ttfa={fmt((t.get('rec') or {}).get('client_ttfa_ms'))}" for t in turns) +
                  f" log={sc.get('log_delta')}")
w()

# ---- protocol ----
pre = {t["name"]: t for t in (S.get("proto_pre") or {}).get("tests", [])}
post = {t["name"]: t for t in (S.get("proto_post") or {}).get("tests", [])}
w("## PROTOCOL")
for key, label in (("proto_pre", "PRE"), ("proto_post", "POST")):
    if key in S:
        p = S[key]
        w(f"- {label}: n_tests={p['n_tests']} n_pass={p['n_pass']} n_pass_with_guard={p.get('n_pass_with_guard')} alive_same={p['n_alive_same_conn']} exc={p['n_exceptions']} health_after={(p.get('health_after') or {}).get('ok')}")
        for n, d in (p.get("deltas") or {}).items():
            w(f"  - {n}: rss {d.get('rss_before_kb')}→{d.get('rss_after_kb')} ({d.get('rss_delta_kb')} kB), fds {d.get('fds_before')}→{d.get('fds_after')} ({d.get('fds_delta')}), threads {d.get('threads_before')}→{d.get('threads_after')} ({d.get('threads_delta')})")
w()
w("| 测试 | pre pass | pre guard | pre alive | pre exc/closed | post pass | post guard | post alive | post exc/closed | post 细节 |")
w("|---|---|---|---|---|---|---|---|---|---|")
for n in list(pre.keys()) or list(post.keys()):
    a = pre.get(n) or {}
    b = post.get(n) or {}
    def det(t):
        if not t:
            return "—"
        bits = []
        if t.get("asr_text"):
            bits.append(f"asr={t['asr_text']}")
        if t.get("client_ttfa_ms") is not None:
            bits.append(f"ttfa={t['client_ttfa_ms']}")
        if t.get("recovery_ok") is not None:
            bits.append(f"rec={t['recovery_ok']}" + (f":{t.get('recovery_error')}" if t.get('recovery_error') else ""))
        if t.get("idle_s") is not None:
            bits.append(f"idle={t['idle_s']}s")
        if t.get("rows"):
            bits.append("rows=" + str([(r.get("i"), r.get("ok"), r.get("asr_text"), r.get("client_ttfa_ms")) for r in t["rows"]]))
        return esc("; ".join(bits))
    def ex(t):
        if not t:
            return "—"
        exs = []
        if t.get("exception"):
            exs.append(str(t["exception"]).split("(")[0])
        if t.get("closed_code") is not None:
            exs.append(f"closed={t['closed_code']}")
        if t.get("error"):
            exs.append(f"err={t['error']}")
        return esc(", ".join(exs) or "—")
    w(f"| {n} | {a.get('pass')} | {a.get('pass_with_guard')} | {a.get('alive_same_conn')} | {ex(a)} | {b.get('pass')} | {b.get('pass_with_guard')} | {b.get('alive_same_conn')} | {ex(b)} | {det(b)} |")
w()

# ---- soak ----
if "soak" in S:
    sk = S["soak"]
    w("## SOAK_SUMMARY")
    w(f"- turns={sk.get('n_turns')} elapsed={sk.get('elapsed_s')}s target={sk.get('target_seconds')} gate={sk.get('n_gate_pass')}/{sk.get('n_turns')} fail={sk.get('gate_fail_indices')} replay_strict={sk.get('n_replay_strict_pass')}/{sk.get('n_turns')} replay_fail={sk.get('replay_fail_indices')}")
    w(f"- asr_exact_norm_rate={sk.get('asr_exact_norm_rate')} log_totals={json.dumps(sk.get('log_totals'), ensure_ascii=False)}")
    w(f"- metrics={json.dumps(sk.get('metrics'), ensure_ascii=False)}")
    w(f"- drift={json.dumps(sk.get('drift_first_vs_last_third'), ensure_ascii=False)}")
    w(f"- health_end={(sk.get('health_end') or {}).get('ok')} turn_durations={json.dumps(sk.get('turn_durations_s'), ensure_ascii=False)}")
    sysmon = sk.get("sysmon") or {}
    w("### SOAK_SYSMON")
    w(f"- n={sysmon.get('n')} duration_s={sysmon.get('duration_s')}")
    for name in ("gateway", "asr", "tts", "llm"):
        d = sysmon.get(name) or {}
        w(f"- {name}: rss_kb pcts={json.dumps(d.get('rss_kb'))} delta={d.get('rss_delta_kb')} kB; fds pcts={json.dumps(d.get('fds'))} delta={d.get('fds_delta')}; threads pcts={json.dumps(d.get('threads'))} delta={d.get('threads_delta')}")
    for key in ("MemAvailable_kb", "SwapUsed_kb", "gpu_freq_hz", "cpu_freq_khz", "temp_gpu_mC", "temp_cpu_mC"):
        if key in sysmon:
            w(f"- {key}: {json.dumps(sysmon[key], ensure_ascii=False)}")
    w("### SOAK_TURNS")
    raw_path = os.path.join(BASE, "soak", "soak_E.json")
    raw_turns = {t.get("i"): t for t in (json.load(open(raw_path, encoding="utf-8")).get("turns", []) if os.path.exists(raw_path) else [])}
    w("| i | 名称 | 类别 | wall s | gate | replay | err | ASR | CER | TTFA ms | gap ms | under ms | margin ms | retry | 保存 PCM |")
    w("|---:|---|---|---:|---|---|---|---|---:|---:|---:|---:|---:|---:|---|")
    for t in sk.get("turns", []):
        rt = raw_turns.get(t.get("i"), {})
        rec = rt.get("rec") or {}
        w(f"| {t.get('i')} | {t.get('name')} | {t.get('category')} | {fmt(t.get('wall_s'))} | {t.get('gate_pass')} | {t.get('replay_strict_ok')} | {rec.get('error') or ''} | {esc(rec.get('asr_text'))} | {fmt(t.get('asr_cer'),3)} | {fmt(rec.get('client_ttfa_ms'))} | {fmt(rec.get('max_gap_ms'))} | {fmt(rec.get('max_underrun_ms'))} | {fmt(rec.get('min_arrival_margin_ms'))} | {(rt.get('log_delta') or {}).get('tts_retry')} | {os.path.basename(t.get('saved_pcm') or '')} |")
    w()

# ---- audio ----
if "audio" in S:
    au = S["audio"]
    corr_path = os.path.join(BASE, "analysis", "audio_corrected.json")
    if os.path.exists(corr_path):
        au = json.load(open(corr_path, encoding="utf-8"))
    w("## AUDIO")
    w(f"n={au.get('n')} sr={au.get('sr')} asr_url={au.get('asr_url')}")
    w("| 标签 | 类别 | dur s | bytes | even | peak dBFS | clip frac | RMS dBFS | DC | 静音比 | 首/尾静音 ms | 内部停顿 pcts | ≥300ms | dup | 回环 ASR | CER vs LLM | exact vs LLM | err |")
    w("|---|---|---:|---:|---|---:|---:|---:|---:|---:|---|---|---:|---|---|---:|---|---|")
    for r in au.get("rows", []):
        ar = r.get("asr_roundtrip") or {}
        cer = r.get("asr_cer_vs_llm", r.get("asr_cer"))
        ex = r.get("asr_exact_norm_vs_llm", r.get("asr_exact_norm"))
        w(f"| {esc(r.get('label'))} | {r.get('category')} | {r.get('duration_s')} | {r.get('bytes')} | {(r.get('format') or {}).get('even_bytes')} | {r.get('peak_dbfs')} | {r.get('clip_frac')} | {r.get('rms_dbfs')} | {r.get('dc_offset')} | {r.get('silence_ratio')} | {r.get('leading_silence_ms')}/{r.get('trailing_silence_ms')} | {esc(json.dumps(r.get('internal_pauses_ms'), ensure_ascii=False))} | {r.get('internal_gap_count_ge_300ms')} | {json.dumps(r.get('dup_prefix'), ensure_ascii=False)} | {esc(ar.get('text'))} | {cer} | {ex} | {esc(r.get('asr_error') or '')} |")
    w()

with open(OUT, "w", encoding="utf-8") as fh:
    fh.write("\n".join(lines) + "\n")
print("wrote", OUT, len(lines), "lines")
