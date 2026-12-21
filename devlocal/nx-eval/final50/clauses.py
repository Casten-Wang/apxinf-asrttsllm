"""从 nx-eval 根目录离线核验常规集。只在新建的 reports/clauses50* 目录写报告。
python3 -B final50/clauses.py reports/clauses50Self --self-test
python3 -B final50/clauses.py reports/clauses50 --arms L47 S47
"""
import argparse
import json
import re
import statistics
import sys
import wave
from pathlib import Path as P

ROOT = P(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import compare16
import matrix17
import voice_readback
from final47 import clock
from readback import readback as rb

PREFIX = {'F32': 'cycle32', 'L47': 'late47', 'S47': 'bang47'}
READS = {'L47': 'rbLate47', 'S47': 'rbBang47'}
TARGET = {'w06_long_input': '早餐', 'p04_long_pause600': '早餐', 'n04_q_pause350': '公园'}
GROUPS = ['早餐', '公园', '其余', '全部']


def fragment(ev):
    path = P('runs/rbStrong29/readback.jsonl')
    [(i, r)] = [(i, r) for i, r in enumerate(ev.lines(path), 1) if r['tag'] == 'n04_q_pause350_a0_0']
    assert r['status'] == 'ok' and r['chunks'][0]['stopped_reason'] == 'eos'
    assert r['heard'] == ''.join(c['text'] for c in r['chunks']) and rb.score(r['ref'], r['heard']) == r['score']
    return dict(text=r['ref'], pcm_sha256=r['pcm_sha256'], heard=r['heard'], score=r['score'],
                source=path.resolve().as_uri()+f'#L{i}')


def analyze(ev, raw, listening, timing, audit, example):
    path = P(raw['source_path'])
    v = ev.lines(path/'voice.jsonl')[listening['line']-1]
    cs = [dict(e, event_ms=t) for t, e in v['events'] if e['type'] == 'tts_clause']
    assert [c['clause_idx'] for c in cs] == list(range(len(cs)))
    assert all(c['sample_rate'] == 24000 and c['attempts'] >= 1 and
               type(c['failed']) is bool and type(c['tail_cut']) is bool for c in cs)
    retries = sum(c['attempts']-1 for c in cs)
    assert not listening['retries'] or retries == int(listening['retries'])
    same_text = rb.norm(''.join(c['text'] for c in cs)) == rb.norm(v['reply'])
    pcm = b''
    if listening['pcm_sha256']:
        wav = path/(v['tag']+'.wav')
        ev.add(wav)
        with wave.open(str(wav), 'rb') as f:
            pcm = f.readframes(f.getnframes())
        assert clock.sha(pcm) == listening['pcm_sha256']
    pos = 0
    for c in cs:
        end = pos + round(c['audio_ms']*24)*2
        c['pcm_sha256'] = clock.sha(pcm[pos:end]) if end > pos and pcm else None
        c['covered'] = bool(c['pcm_sha256'] and c['speech_ms'] > 0 and not c['failed'] and not c['tail_cut'])
        if c['pcm_sha256'] == example['pcm_sha256'] and c['text'] == example['text']:
            c['historical_fragment'] = example
        pos = end
    if pcm:
        assert pos == len(pcm), v['id']
    read = dict(status='absent', score=None)
    if audit:
        assert audit['source'] == timing['source'] and audit['reply'] == v['reply']
        ok = audit['scored'] and audit['status'] == 'verified' and 'non_eos' not in audit['risks']
        read = dict(status=audit['status'], risks=audit['risks'], exclusions=audit['excluded'],
                    source=audit['readback'], heard=audit.get('heard'), score=audit.get('reply_score') if ok else None)
    return dict(arm=timing['arm'], id=v['id'], group=TARGET.get(v['id'], '其余'), source=timing['source'],
                audio=listening['audio'], pcm_sha256=timing['pcm_sha256'], reply=v['reply'], asr=v['asr'],
                sha256=v['sha256'], eos=v['eos'], onset_ms=timing['actual']['ms'], playback=timing['actual']['playback'],
                joint=timing['actual']['joint1000'], reasons=timing['playback_exclusions'],
                max_stall_ms=timing['max_stall_ms'], underrun_ms=listening['web_underrun_ms'],
                clauses=cs, same_text=same_text, retries=retries, readback=read,
                covered=bool(cs and same_text and all(c['covered'] for c in cs)))


def pair(base, r):
    assert clock.identity(base) == clock.identity(r)
    def delta(k):
        return None if None in (r[k], base[k]) else r[k]-base[k]
    return dict(same_reply=r['reply'] == base['reply'], same_asr=r['asr'] == base['asr'],
                same_audio=bool(r['pcm_sha256'] and r['pcm_sha256'] == base['pcm_sha256']),
                same_split=[c['text'] for c in r['clauses']] == [c['text'] for c in base['clauses']],
                onset_ms=delta('onset_ms'), max_stall_ms=delta('max_stall_ms'), retries=delta('retries'),
                covered=delta('covered'), playback=delta('playback'), joint=delta('joint'))


def line(*fields):
    return '|'+'|'.join(str(f).replace('|', '／').replace('\n', ' ') for f in fields)+'|'


def table(header):
    keys = header.split()
    return [line(*keys), line(*['---']*len(keys))]


def num(x):
    return '—' if x is None else f'{x:.1f}'


def stats(rows, key):
    xs = [r[key] for r in rows if r[key] is not None]
    return ' / '.join(num(x) for x in (statistics.median(xs), sorted(xs)[(95*len(xs)-1)//100])) if xs else '—'


def report(arms, rows):
    md = ['# 常规集分句回归', '', '仅 F32 基线自测，尚未比较候选。' if len(arms)==1 else '各候选独立对照 F32。同编号、输入音频摘要和结束方式配对。', '',
          '早餐两条为同一需求，公园仅一条。覆盖要求分句拼接与回复归一后一致，且每段有语音、未失败、未截尾。覆盖不能证明每个字都读出。重试是各段尝试数减一的总和。', '',
          '首声取实录输入末音到模拟网页持续出声，起播及断供后加 20 ms，50 ms 内三个完整活跃窗之间无断供。断流限首末活跃窗间，最长取单次。时延为可测轮次 P50 / P95，单位毫秒。播放沿用完整窗口审计，要求技术判定通过、无可见分句异常及超过 300 ms 的断流等。限时还要求首声 ≤1 秒。', '']
    md += table('版本 组别 轮数 覆盖轮 覆盖段/总段 失败/截尾段 重试段/重试数 可测 首声 最长断流 长断流轮 播放 限时 整轮回读/有差异')
    for g in GROUPS:
        for a in arms:
            rr = [r for r in rows if r['arm']==a and (g=='全部' or r['group']==g)]
            cs = [c for r in rr for c in r['clauses']]
            scores = [r['readback']['score'] for r in rr if r['readback']['score']]
            md.append(line(a, g, len(rr), sum(r['covered'] for r in rr), f"{sum(c['covered'] for c in cs)}/{len(cs)}",
                           f"{sum(c['failed'] for c in cs)}/{sum(c['tail_cut'] for c in cs)}",
                           f"{sum(c['attempts']>1 for c in cs)}/{sum(r['retries'] for r in rr)}",
                           sum(r['onset_ms'] is not None for r in rr), stats(rr,'onset_ms'), stats(rr,'max_stall_ms'),
                           sum((r['max_stall_ms'] or 0)>300 for r in rr), sum(r['playback'] for r in rr),
                           sum(r['joint'] for r in rr), f"{len(scores)}/{sum(bool(s['edits']) for s in scores)}" if scores else '未计分'))
    md += ['', '## 分句与回读疑点', '', '同系 ASR 整轮回读仅计来源、分块、音频、评分核验通过且正常结束的样本。缺测保留未知。历史片段仅在文本和 PCM 摘要同时一致时引用，单列为旁证。自动回读差异需复听。', '']
    for r in rows:
        key = r['arm']+' '+r['id']
        for i, c in enumerate(r['clauses'], 1):
            if not c['covered'] or (r['group']=='早餐' and '避免长期' in c['text']) or (r['group']=='公园' and i in [2,3]):
                state = '失败' if c['failed'] else '截尾' if c['tail_cut'] else '有声' if c['covered'] else '缺音'
                md.append(f"- {key} 第 {i} 段「{c['text']}」{state}，尝试 {c['attempts']} 次，合成 {num(c['tts_ms'])} ms，音频 {num(c['audio_ms'])} ms。{c.get('error','')}")
                if 'historical_fragment' in c:
                    h = c['historical_fragment']
                    md.append(f"  - [同音频片段]({h['source']})回读「{h['heard']}」，疑似缺字 {'、'.join(s['text'] for s in h['score']['dropped_spans'])}。")
        read = r['readback']
        s = read['score']
        if s and (s['edits'] or r['group']!='其余'):
            md.append(f"- {key} [整轮回读]({read['source'][0]})有 {s['edits']} 处编辑，删除 {s['deletions']} 字。原文「{r['reply']}」回读「{read['heard']}」")
        elif not s and read['status']!='absent':
            md.append(f"- {key} 回读未计分，状态 {read['status']}，{read['risks']}，{read['exclusions']}。")
    md += ['', '## 同输入逐轮对照', '', '差值为候选减 F32。四项相同依次为转写、回复、分句文本、输出 PCM。变更列依次为覆盖、播放、限时，+1 表示新增通过，−1 表示失去通过。', '']
    md += table('版本 输入 覆盖 首声 重试 累计断流 最长断流 四项相同 首声差 重试差 最长断流差 变更 整轮回读编辑数')
    for r in sorted(rows, key=lambda r: (GROUPS.index(r['group']),r['id'])):
        d = r.get('delta')
        change = ['—']*5 if not d else ['/'.join('是' if d['same_'+k] else '否' for k in ('asr','reply','split','audio')),
                    num(d['onset_ms']), d['retries'], num(d['max_stall_ms']), '/'.join(f'{d[k]:+d}' for k in ('covered','playback','joint'))]
        md.append(line(r['arm'], f"[{r['id']}]({r['source']})"+(f" [音频]({r['audio']})" if r['audio'] else ''),
                       '是' if r['covered'] else '否', num(r['onset_ms']), r['retries'], num(r['underrun_ms']),
                       num(r['max_stall_ms']), *change, (r['readback']['score'] or {}).get('edits','—')))
    return '\n'.join(md)+'\n'


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('out', type=P)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--self-test', action='store_true')
    mode.add_argument('--arms', nargs='+', choices=list(READS), default=list(READS))
    p.add_argument('--read', action='append', help='补充回读运行名，可重复指定')
    a = p.parse_args()
    if not __debug__ or P.cwd()!=ROOT or a.out.parent!=P('reports') or not re.fullmatch('clauses50[0-9A-Za-z_-]*', a.out.name):
        p.error('从 nx-eval 根目录运行，启用断言并指定新建 reports/clauses50* 目录')
    arms = ['F32'] + ([] if a.self_test else a.arms)
    paths = {k: P('runs', PREFIX[k]+'-common') for k in arms}
    assert len(paths)==len(arms)
    for d in paths.values():
        if not (d/'voice.jsonl').is_file():
            p.error(f'缺少本地常规集 {d}，可用 --self-test 仅核验 F32')
    labels = (a.read or []) + [READS[k] for k in arms[1:] if (P('runs')/READS[k]/'readback.jsonl').exists()]
    assert all(re.fullmatch('[A-Za-z0-9_-]+', name) for name in labels)
    reads = [P('runs', name) for name in dict.fromkeys(labels)]
    for d in reads:
        assert matrix17.readproof(d) & set(map(str,paths.values())), d
    ev = clock.Evidence()
    inputs = clock.Inputs(ev)
    example = fragment(ev)
    for script in [__file__, compare16.__file__, matrix17.__file__, clock.__file__, voice_readback.__file__, rb.__file__]:
        ev.add(script)
    a.out.mkdir()
    folder = a.out/'common'
    compare16.make('common', [f'{k}:fit{k}:{PREFIX[k]}' for k in arms], folder, reads, draws=0)
    audits = {}
    if reads:
        proof = voice_readback.collect(list(paths.items()), reads)
        for path, sha in proof['sha256'].items():
            ev.add(path, sha)
        audits = {(r['label'], r['id']):r for r in proof['rows']}
    raw = clock.table(folder/'rows.csv')
    listening = ev.read(folder/'listening.json')
    assert len(raw)==len(listening)==25*len(arms)
    rows, notices = [], set()
    for rec, l in zip(raw, listening):
        timing = clock.analyze_row(ev, inputs, 'common', rec, l, notices)
        rows.append(analyze(ev, rec, l, timing, audits.get((l['arm'],l['id'])), example))
    base = {r['id']:r for r in rows if r['arm']=='F32'}
    assert len(base)==25 and set(TARGET)<=base.keys()
    for arm in arms[1:]:
        rr = [r for r in rows if r['arm']==arm]
        assert {r['id'] for r in rr}==base.keys() and len(rr)==25
        for r in rr:
            r['delta'] = pair(base[r['id']], r)
    if a.self_test:
        assert sum(len(r['clauses']) for r in rows)==167
        assert {r['id'] for r in rows if not r['covered']} == set(TARGET)
        assert all(base[k]['clauses'][17]['error']=='no_speech_onset' for k in TARGET if TARGET[k]=='早餐')
        assert base['n04_q_pause350']['clauses'][1]['historical_fragment']['score']['deletions']==6
        assert all(pair(r,r)['same_audio'] and pair(r,r)['onset_ms']==0 for r in rows)
    matrix17.save(a.out/'rows.json', rows)
    (a.out/'report.md').write_text(report(arms, rows))
    for path in a.out.rglob('*'):
        if path.is_file():
            ev.add(path)
    matrix17.save(a.out/'checksums.json', ev.hashes)
    print(a.out/'report.md', len(rows), '轮')


if __name__=='__main__':
    main()
