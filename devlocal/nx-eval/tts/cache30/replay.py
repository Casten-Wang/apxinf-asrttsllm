#!/usr/bin/env python3
"""Counterfactual LRU replay over captured PCM metadata. No live cache, no stored audio."""
from collections import OrderedDict
import json
import sys
from evidence import BASE, HERE, ev, load, need


def clean(c):
    n = c.get('native')
    return bool(n and n.get('complete') is True and n.get('text') == c['primary'] == c['tts_text']
                and c['attempts'] == 1 and c['failed'] is False and c['tail_cut'] is False
                and not c['error'] and not c['flags'] and c['active_ms'] >= 100
                and c['pcm_bytes'] > 0 and c['pcm_bytes'] == sum(c['packet_bytes'])
                and all(type(x) is int and x > 0 and x%2 == 0 for x in c['packet_bytes']))


def match(original, observed):
    return dict(source=original['ref'], target=observed['ref'],
                same_pcm=original['pcm_sha256']==observed['pcm_sha256'],
                same_packets=original['packet_bytes']==observed['packet_bytes'],
                same_key=all(original[k]==observed[k] for k in ('text','primary','continuation')),
                both_clean=clean(original) and clean(observed))


def scope(t):
    return tuple(t[k] for k in ('connection','settings','voice','worker_generation','sample_rate'))


def audit_repeats(turns):
    pairs, seen, previous = [], {}, None
    for t in turns:
        if previous != scope(t):
            seen.clear()
            previous = scope(t)
        for c in t['clauses']:
            if c['text'] in seen:
                pairs.append(match(seen[c['text']], c))
        for c in t['clauses']:
            seen.setdefault(c['text'],c)
    return pairs


def simulate(turns, entries, max_bytes, item_bytes, *, require_proof=True, source='clause', later_only=False):
    """Track resident entries by size, never copy PCM. All writes land at turn end.

    A hit depends only on the prior entry and current request, never the future waveform.
    Observed current PCM, packet equality and time are evaluated afterwards.
    """
    need(all(type(v) is int and v>=0 for v in (entries,max_bytes,item_bytes)), 'capacity')
    need(source in {'clause','turn','commit'}, 'policy')
    table = OrderedDict()
    used = peak = high_count = evictions = oversize = 0
    previous = None
    hits, targets = [], []
    for t in turns:
        if previous != scope(t):
            table.clear()
            used = 0
            previous = scope(t)
        if (not entries or not max_bytes or not item_bytes or t['cancelled'] is not False
                or t['adopted'] is not True or t['delivered'] is not True):
            continue
        if require_proof and not t.get('worker_generation'):
            continue
        parts = t['clauses']
        admit = (not require_proof or t.get('playback_ack') is True)
        if source=='turn':
            admit = admit and all(clean(c) for c in parts)
        elif source=='commit':
            admit = admit and not any(c['failed'] or c['tail_cut'] for c in parts)
        pending = OrderedDict()
        for c in parts:
            if later_only and not c['index']:
                continue
            key = c['text'], c['primary'], c['continuation']
            if key in table:
                hits.append(match(table[key],c))
                targets.append(c)
                table.move_to_end(key)
            elif admit and clean(c):
                if c['pcm_bytes'] > min(item_bytes,max_bytes):
                    oversize += 1
                else:
                    pending.setdefault(key,c)
        for k,c in pending.items():
            while table and (len(table) >= entries or used + c['pcm_bytes'] > max_bytes):
                _, old = table.popitem(last=False)
                used -= old['pcm_bytes']
                evictions += 1
            table[k] = c
            used += c['pcm_bytes']
            peak, high_count = max(peak,used), max(high_count,len(table))
    return dict(entries=entries, max_bytes=max_bytes, item_bytes=item_bytes, require_proof=require_proof,
                source=source, later_only=later_only, hits=len(hits), first=sum(c['index']==0 for c in targets),
                equal=sum(h['same_pcm'] and h['same_packets'] and h['both_clean'] for h in hits),
                sample_bytes=sum(c['pcm_bytes'] for c in targets), packets=sum(len(c['packet_bytes']) for c in targets),
                observed_tts_ms=round(sum(c['tts_ms'] for c in targets),2),
                observed_native_ms=round(sum(c['native']['total_ms'] for c in targets),2) if all(c['native'] for c in targets) else None,
                peak_bytes=peak, peak_entries=high_count, evictions=evictions, oversize=oversize, pairs=hits)


def calculate(data):
    turns = data['turns']
    parts = [c for t in turns for c in t['clauses']]
    data['counts'] = dict(clauses=len(parts), turns=len(turns), adopted=sum(t['adopted'] for t in turns),
                          clean=sum(clean(c) for c in parts), cut=sum(c['tail_cut'] for c in parts),
                          failed=sum(c['failed'] for c in parts), retried=sum(c['attempts']>1 for c in parts),
                          pcm_bytes=sum(c['pcm_bytes'] for c in parts), tts_ms=round(sum(c['tts_ms'] for c in parts),2),
                          ack=sum(t['playback_ack'] is True for t in turns),
                          worker_generation=sum(bool(t['worker_generation']) for t in turns))
    data['repeats'] = audit_repeats(turns)
    # Upper bound uses exact sample totals so no eligible entry can be evicted.
    ceiling = len(parts), data['counts']['pcm_bytes'], max(c['pcm_bytes'] for c in parts)
    data['policies'] = {'strict':simulate(turns,*ceiling)}
    for policy in ('clause','commit','turn'):
        for later in (False,True):
            key = policy+('_later' if later else '')
            data['policies'][key] = simulate(turns,*ceiling,require_proof=False,source=policy,later_only=later)
    data['capacity'] = []
    for entries,kb,item in [(0,0,0),(1,128,128),(4,256,128),(8,512,128),(16,512,128),(16,1024,128),
                            (32,1024,128),(32,2048,128),(32,2048,64),(32,2048,256)]:
        data['capacity'].append([simulate(turns,entries,kb*1024,item*1024,require_proof=False,source=policy)
                                 for policy in ('clause','commit','turn')])
    return data


def report(data):
    c,p,n = data['counts'],data['policies'],data['native']
    rows = {c['ref']:c for t in data['turns'] for c in t['clauses']}
    def link(ref):
        return f"[{ref}]({(BASE/'voice.jsonl').as_uri()}#L{rows[ref]['line']})"
    h = p['clause']
    queued = sum(t['queue_end_minus_final_ms']>0 for t in data['turns'])
    pending = sum(rows[pair['source']]['queue_end_minus_final_ms']>0 for pair in h['pairs'])
    lines = ['# B 连续对话的同连接重复分句', '',
        f"两条连接各 14 轮，{c['adopted']}/{c['turns']} 轮采用投机结果。{c['clauses']} 句里 {c['clean']} 句通过逐句检查，{c['cut']} 句截尾，{c['failed']} 句失败，{c['retried']} 句重试过。",
        f"跨轮同连接原文重复 {len(data['repeats'])} 次。假定同一进程音色与设置不变，按逐句合格的首次正式交付结果回放，最多命中 {h['hits']} 次，其中首句 {h['first']} 次、后续 {h['hits']-h['first']} 次。{h['equal']} 次复核为 PCM 与分包均相同且两端合格。",
        f"重复目标合计 {h['packets']} 包，{h['sample_bytes']:,} 字节，{h['sample_bytes']/48000:.3f} 秒 PCM。网关记录的这些句子耗时合计 {h['observed_tts_ms']:.2f} ms，全部分句 {c['tts_ms']:.2f} ms。按有文本的 worker 返回记录复核，重复目标合计 {h['observed_native_ms']} ms。多段可重叠，投机首句可能已提前准备，不能据此给出端到端提速。",
        '', f"客户端播完回执 {c['ack']} 轮，带 worker 代次的记录 {c['worker_generation']} 轮，严格可证复用 {p['strict']['hits']} 次。B 的客户端只记录接收数据，真实听完情况未知。",
        f"按网页空队列启动延迟 20 ms 回放，{queued}/{c['turns']} 轮的队列末尾晚于 `llm_final`。{h['hits']} 次假想命中里有 {pending} 次的来源句在原轮 `llm_final` 时仍预计有 PCM 待播。此处按重复机会计数，队列重建不证明实际播出或实际被切断。",
        '', '## 仅改变原句入库条件的上限', '',
        '|原句入库条件|全部命中|首句|仅缓存后续分句|原句与目标均干净且包和 PCM 相同|', '|---|---:|---:|---:|---:|']
    for k,label in [('clause','单句通过'),('commit','另要求原轮无失败和截尾'),('turn','另要求原轮全部分句通过')]:
        v=p[k]
        lines.append(f"|{label}|{v['hits']}|{v['first']}|{p[k+'_later']['hits']}|{v['equal']}|")
    lines += ['', '所有列均只用之前轮次的入库项。只模拟目标走正式采纳路径，不用目标轮未来的异常决定查询。仅在普通非投机分支接入，本批覆盖为零。',
              '', '## 有界回放', '', '|条数|总 KiB|单项 KiB|逐句|原轮无失败和截尾|原轮全部通过|逐句峰值字节|逐句淘汰|', '|---:|---:|---:|---:|---:|---:|---:|---:|']
    for q,a,b in data['capacity']:
        lines.append(f"|{q['entries']}|{q['max_bytes']//1024}|{q['item_bytes']//1024}|{q['hits']}|{a['hits']}|{b['hits']}|{q['peak_bytes']}|{q['evictions']}|")
    lines += ['', '只计每条连接已入库 PCM 负载，未含索引、分包对象、暂存或任务开销。切换连接立即清空。',
              '', '## 同连接原文重复的逐条核对', '', '|初次轮/句|再现轮/句|原始分句|续句属性|再现 PCM 字节|包数|同 PCM / 同分包|逐句检查|',
              '|---|---|---|---|---:|---:|---|---|']
    yes = lambda v:'是' if v else '否'
    for m in data['repeats']:
        a,b = rows[m['source']],rows[m['target']]
        text = b['text'].replace('\n','\\n').replace('|','\\|')
        check = '通过' if m['both_clean'] and m['same_key'] else '排除，'+('、'.join(dict.fromkeys(a['flags']+b['flags'])) or '键或证据不符')
        lines.append(f"|{link(a['ref'])}|{link(b['ref'])}|{text}|{yes(b['continuation'])}|{b['pcm_bytes']}|{len(b['packet_bytes'])}|{yes(m['same_pcm'])} / {yes(m['same_packets'])}|{check}|")
    lines += ['', '## 核验边界', '',
        f"网关 {n['attempts']} 次尝试。原生 [tts.log]({(BASE/'tts.log').as_uri()}) 有 {n['returned']} 条带文本返回，其中 {n['complete']} 条 `complete=True`。复原的未截尾末次候选文本整个序列与这些返回相同。另有 {len(n['broken_pipe_lines'])} 次断管，原生结果总数多 {n['excess_records']} 条。没有逐请求 ID，断管归属和投机原因无法唯一核实。",
        '', f"[replay.json]({(HERE/'replay.json').as_uri()}) 保留完整哈希、实际包长、源位置、候选文本、原生返回行和各策略的配对。方法与安全限制见 [README.md]({(HERE/'README.md').as_uri()})。", '']
    return '\n'.join(lines)


def main():
    try:
        data = calculate(load())
        text = report(data)
        status = 0
    except ev.FAIL as err:
        data = {'error':str(err)}
        text = '# 回放未通过核验\n\n'+str(err)+'\n'
        status = 2
    ev.path(HERE,'replay.json').write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)+'\n')
    ev.path(HERE,'replay.md').write_text(text)
    print(text.split('\n')[2])
    return status


if __name__ == '__main__':
    sys.exit(main())
