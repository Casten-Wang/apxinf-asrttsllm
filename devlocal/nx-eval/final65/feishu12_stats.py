#!/usr/bin/env python3
"""Compute comparable stats for the Feishu 12-item test set runs."""
import json, math, re, statistics, sys, unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TAILS = [340, 190, 190, 230, 100, 180, 270, 320, 150, 250, 180, 510]


def norm(s):
    s = unicodedata.normalize('NFKC', s or '')
    return re.sub(r'[\s\W_]+', '', s, flags=re.UNICODE)


def pct(x, p):
    x = sorted(x)
    return x[max(0, math.ceil(p * len(x)) - 1)]


def load(label):
    p = ROOT / 'runs' / label / 'voice.jsonl'
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


def mem_min(label):
    p = ROOT / 'runs' / label / 'memory.tsv'
    if not p.exists():
        return None, None
    voice = []
    allv = []
    for l in p.read_text().splitlines()[1:]:
        f = l.split('\t')
        if len(f) < 4 or not f[1].strip().isdigit():
            continue
        v = int(f[1])
        allv.append(v)
        if f[3].strip() == 'voice12.py':
            voice.append(v)
    return (min(voice) / 1024 if voice else None), (min(allv) / 1024 if allv else None)


def stats(label):
    rows = load(label)
    n = len(rows)
    voice, actual, stalls, worsts, lastp, lens, cjks = [], [], [], [], [], [], []
    asr, ttft, clause, ttsf, ttfa = [], [], [], [], []
    longn = anyn = comp = err = asrok = split = barge = 0
    q10_ok = None
    for i, r in enumerate(rows):
        tail = TAILS[i] if i < len(TAILS) else 0
        v = r.get('voice_ms')
        st = r.get('stall_ms') or 0
        w = r.get('worst_ms') or 0
        if v is not None:
            voice.append(v)
            actual.append(v + tail)
        stalls.append(st)
        worsts.append(w)
        if w > 300:
            longn += 1
        if st > 0:
            anyn += 1
        tl = r.get('timeline') or []
        if tl:
            lastp.append(tl[-1][0] + tail)
        reply = r.get('reply') or ''
        lens.append(len(norm(reply)))
        cjks.append(len(re.findall(r'[\u4e00-\u9fff]', reply)))
        m = r.get('metrics') or {}
        for key, dest in [('asr_ms', asr), ('llm_ttft_ms', ttft), ('first_clause_ready_ms', clause),
                          ('tts_first_ms', ttsf), ('ttfa_ms', ttfa)]:
            if m.get(key) is not None:
                dest.append(m[key])
        comp += bool(r.get('compromised'))
        err += bool(r.get('error'))
        a = ''.join(r.get('asr') or [])
        asrok += norm(a) == norm(r.get('ref'))
        if len(r.get('asr') or []) != 1:
            split += 1
        barge += int(r.get('barge') or 0)
        if r.get('id') == 'q10':
            q10_ok = ('公园' in reply or '散步' in reply)
    vmin, amin = mem_min(label)
    return {
        'label': label, 'n': n,
        'voice_mean': statistics.mean(voice), 'voice_max': max(voice),
        'voice_p50': pct(voice, .5), 'voice_p95': pct(voice, .95),
        'actual_mean': statistics.mean(actual), 'actual_max': max(actual),
        'actual_p50': pct(actual, .5), 'actual_p95': pct(actual, .95),
        'stall_turn_mean_s': statistics.mean(stalls) / 1000,
        'stall_max_single_s': max(worsts) / 1000,
        'stall_total_s': sum(stalls) / 1000,
        'turns_any_stall': anyn, 'turns_long_gt300': longn,
        'last_packet_mean_s': statistics.mean(lastp) / 1000 if lastp else None,
        'last_packet_max_s': max(lastp) / 1000 if lastp else None,
        'reply_len_mean': statistics.mean(lens), 'reply_cjk_mean': statistics.mean(cjks),
        'asr_ms_mean': statistics.mean(asr) if asr else None,
        'llm_ttft_mean': statistics.mean(ttft) if ttft else None, 'llm_ttft_n': len(ttft),
        'clause_mean': statistics.mean(clause) if clause else None,
        'tts_first_mean': statistics.mean(ttsf) if ttsf else None,
        'tts_first_median': statistics.median(ttsf) if ttsf else None,
        'tts_first_max': max(ttsf) if ttsf else None,
        'ttfa_mean': statistics.mean(ttfa) if ttfa else None,
        'min_avail_voice_gib': vmin, 'min_avail_all_gib': amin,
        'compromised': comp, 'errors': err, 'asr_exact': asrok, 'split_asr_turns': split,
        'barge_events': barge, 'q10_history_ok': q10_ok,
    }


def main():
    labels = sys.argv[1:] or ['t12-ah', 't12-b', 't12-j60']
    out = {l: stats(l) for l in labels}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    print('\n| 指标 | ' + ' | '.join(labels) + ' |')
    print('|---|' + '---|' * len(labels))
    rows = [
        ('首声 actual（末音→可听）均值 / P50 / P95 / 最慢 ms', lambda s: f"{s['actual_mean']:.1f} / {s['actual_p50']:.1f} / {s['actual_p95']:.1f} / {s['actual_max']:.1f}"),
        ('首声 voice（文件末→可听）均值 / P50 / P95 / 最慢 ms', lambda s: f"{s['voice_mean']:.1f} / {s['voice_p50']:.1f} / {s['voice_p95']:.1f} / {s['voice_max']:.1f}"),
        ('单轮断流均值 / 最大单次 s', lambda s: f"{s['stall_turn_mean_s']:.3f} / {s['stall_max_single_s']:.3f}"),
        ('有断流轮数 / >300ms 轮数', lambda s: f"{s['turns_any_stall']}/12 / {s['turns_long_gt300']}/12"),
        ('累计断流 s', lambda s: f"{s['stall_total_s']:.2f}"),
        ('末音→最后一包 均值 / 最慢 s', lambda s: f"{s['last_packet_mean_s']:.2f} / {s['last_packet_max_s']:.2f}"),
        ('回答长度均值（非标点字符 / 汉字）', lambda s: f"{s['reply_len_mean']:.1f} / {s['reply_cjk_mean']:.1f}"),
        ('ASR 耗时均值 ms', lambda s: f"{s['asr_ms_mean']:.1f}"),
        ('LLM 首 token 均值 ms（n）', lambda s: f"{s['llm_ttft_mean']:.1f}（{s['llm_ttft_n']}）"),
        ('首句就绪均值 ms', lambda s: f"{s['clause_mean']:.1f}"),
        ('TTS 首块均值 / 中位 / 最大 ms', lambda s: f"{s['tts_first_mean']:.1f} / {s['tts_first_median']:.1f} / {s['tts_first_max']:.1f}"),
        ('网关 TTFA 均值 ms', lambda s: f"{s['ttfa_mean']:.1f}"),
        ('对话期最低可用内存 GiB（voice 阶段 / 全程）', lambda s: f"{s['min_avail_voice_gib']:.2f} / {s['min_avail_all_gib']:.2f}"),
        ('compromised / error 轮数', lambda s: f"{s['compromised']} / {s['errors']}"),
        ('ASR 整条一致 / 被拆成多段轮数', lambda s: f"{s['asr_exact']}/12 / {s['split_asr_turns']}/12"),
        ('barge_in 事件数 / q10 历史正确', lambda s: f"{s['barge_events']} / {s['q10_history_ok']}"),
    ]
    for name, fn in rows:
        print(f"| {name} | " + ' | '.join(fn(out[l]) for l in labels) + ' |')


if __name__ == '__main__':
    main()
