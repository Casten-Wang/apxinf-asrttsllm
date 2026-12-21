#!/usr/bin/env python3
"""Replay identical conversational prompts in A/B/KV. Use --compare A B KV offline."""
import argparse
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import re
import statistics
import time
from urllib.parse import urlsplit
import uuid


# Fixed assistant replies are the next turn's history, never the evaluated output.
# Each regex is a required fact. This is a recall proxy, not a semantic judge.
DIALOGUES = {
    'outing': [
        ('周六我和小林去苏州，帮我记下目的地。', '好的，目的地是苏州。', ['苏州']),
        ('上午九点在北站集合，几点碰头？', '上午九点在北站碰头。', ['九点|9点|0?9:00']),
        ('我们先去拙政园。第一站是哪儿？', '第一站是拙政园。', ['拙政园']),
        ('午饭想吃松鼠桂鱼，提醒我点什么？', '午饭记得点松鼠桂鱼。', ['松鼠桂鱼|松鼠鳜鱼']),
        ('对了，这趟是和谁一起去的？', '你和小林一起去。', ['小林']),
        ('集合提前半小时，现在是几点？', '现在是上午八点半。', ['八点半|八点三十|8点半|8点30|8:30']),
        ('下午去平江路散步，下午去哪儿？', '下午去平江路。', ['平江路']),
        ('如果下雨就改去博物馆。雨天怎么安排？', '下雨就改去博物馆。', ['博物馆']),
        ('那我们周几出门来着？', '周六出门。', ['周六|星期六|礼拜六']),
        ('晚上六点坐车回来，回程是几点？', '晚上六点回程。', ['六点|6点|18点|18:00']),
        ('午饭要点的那道菜叫什么？', '松鼠桂鱼。', ['松鼠桂鱼|松鼠鳜鱼']),
        ('最后提醒我最新的集合时间和地点。', '上午八点半在北站集合。', ['八点半|八点三十|8点半|8点30|8:30','北站']),
    ],
    'birthday': [
        ('周日给妈妈过生日，帮我记下是谁过生日。', '是妈妈过生日。', ['妈妈|母亲']),
        ('订一个草莓蛋糕，什么口味？', '草莓味蛋糕。', ['草莓']),
        ('蛋糕店在花园路，在哪条路？', '在花园路。', ['花园路']),
        ('一共六个人吃饭，订几人桌？', '订六人桌。', ['六|6']),
        ('爸爸对花生过敏，菜里不能放什么？', '不能放花生。', ['花生']),
        ('蛋糕改成芒果味，现在要哪种口味？', '现在要芒果味。', ['芒果']),
        ('请小王下午三点取蛋糕，谁来取？', '小王来取。', ['小王']),
        ('妹妹也来，算上她总共几位？', '总共七位。', ['七|7']),
        ('要提醒餐厅避开哪种食材？', '要避开花生。', ['花生']),
        ('小王要去哪里，几点取蛋糕？', '下午三点去花园路。', ['花园路','三点|3点|15点|15:00']),
        ('过生日那天是周几？', '是周日。', ['周日|周天|星期天|星期日|礼拜天|礼拜日']),
        ('发条简短提醒，带上最终口味和用餐人数。', '芒果蛋糕，七人用餐。', ['芒果','七|7']),
    ],
}
SYSTEM = '你是中文语音助手。按最新安排回答，用一句简短的中文直接说出答案。'


def requests_for_test():
    for topic, turns in DIALOGUES.items():
        history = [{'role':'system','content':SYSTEM}]
        sid = uuid.uuid4().hex
        for i, (question, answer, facts) in enumerate(turns, 1):
            history.append({'role':'user','content':question})
            body = dict(messages=list(history), temperature=0, seed=42,
                        max_tokens=16, stream=True, enable_thinking=False)
            digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
            body.update(kv_session_id=sid, kv_turn=i, kv_reset=(i == 1))
            yield dict(topic=topic, turn=i, question=question, expected=answer,
                       facts=facts, request_sha256=digest), body
            history.append({'role':'assistant','content':answer})


def read_sse(resp, start):
    first = last = server_first = last_index = None
    chunks, usage, done, finished = [], {}, False, False
    for line in resp:
        if not line.startswith(b'data:'):
            continue
        when = (time.perf_counter() - start) * 1000
        raw = line[5:].strip()
        if raw == b'[DONE]':
            done = True
            break
        event = json.loads(raw)
        if 'error' in event:
            raise RuntimeError(event['error'])
        usage.update(event.get('usage') or {})
        if event.get('ttft_ms') is not None and server_first is None:
            server_first = event['ttft_ms']
        choices = event.get('choices') or []
        if not choices:
            continue
        choice = choices[0]
        finished |= bool(choice.get('finish_reason'))
        delta = (choice.get('delta') or {}).get('content') or choice.get('text') or ''
        if delta:
            chunks.append(delta)
            if first is None and delta.strip():
                first = when
            last = when
            if isinstance(event.get('token_index'), int):
                last_index = event['token_index']
    total = (time.perf_counter()-start)*1000
    text = ''.join(chunks)
    if not (done or finished) or not text.strip():
        raise RuntimeError('empty or incomplete SSE response')
    # Chunk counts can differ from token counts, e.g. for partial UTF-8 tokens.
    n = usage.get('completion_tokens')
    return dict(text=text, ttft_ms=first, total_ms=total, last_delta_ms=last,
                server_ttft_ms=usage.get('ttft_ms', server_first),
                server_total_ms=usage.get('total_ms'), decode_tok_s=usage.get('tok_per_s'),
                prompt_tokens=usage.get('prompt_tokens'), completion_tokens=n,
                indexed_tokens_lower_bound=last_index+1 if last_index is not None else None,
                chunks=len(chunks), chars=len(text), chars_s=len(text)*1000/total,
                wall_tok_s=n*1000/total if n is not None else None,
                kv_hit=usage.get('kv_hit'), kv_cached_tokens=usage.get('kv_cached_tokens'),
                kv_reason=usage.get('kv_reason'), kv_hits=usage.get('kv_hits'),
                token_ids=usage.get('kv_token_ids'), last_sample=usage.get('kv_last_sample'))


def chat(url, body):
    endpoint = urlsplit(url)
    if endpoint.scheme != 'http' or endpoint.hostname not in ('localhost','127.0.0.1'):
        raise ValueError('expected a local HTTP LLM_URL')
    conn = http.client.HTTPConnection(endpoint.hostname, endpoint.port or 18402, timeout=90)
    payload = json.dumps(body, ensure_ascii=False).encode()
    start = time.perf_counter()
    try:
        conn.request('POST','/v1/chat/completions',payload,{'Content-Type':'application/json'})
        with conn.getresponse() as resp:
            if resp.status != 200:
                raise RuntimeError((resp.status, resp.read(512)))
            return read_sse(resp, start)
    finally:
        conn.close()


def summarize(rows):
    def quantiles(key):
        v = sorted(r[key] for r in rows if r.get(key) is not None)
        if not v:
            return None
        return dict(n=len(v),p50=statistics.median(v),p95=v[math.ceil(.95*len(v))-1],
                    mean=statistics.mean(v))
    elapsed = sum(r['total_ms'] for r in rows)/1000
    known = all(r['completion_tokens'] is not None for r in rows)
    indexed = [r['indexed_tokens_lower_bound'] for r in rows]
    hits = [r['kv_hit'] for r in rows if r.get('kv_hit') is not None]
    return dict(n=len(rows), correct=sum(r['correct'] for r in rows),
                accuracy=statistics.mean(r['correct'] for r in rows),
                ttft_ms=quantiles('ttft_ms'), server_ttft_ms=quantiles('server_ttft_ms'),
                total_ms=quantiles('total_ms'), decode_tok_s=quantiles('decode_tok_s'),
                chars_s=sum(r['chars'] for r in rows)/elapsed,
                wall_tok_s=sum(r['completion_tokens'] for r in rows)/elapsed if known else None,
                indexed_wall_tok_s_lower_bound=(sum(indexed)/elapsed
                    if all(n is not None for n in indexed) else None),
                kv_hits=sum(hits) if hits else None, kv_reported=len(hits),
                kv_cached_tokens=sum(r['kv_cached_tokens'] or 0 for r in rows) if hits else None)


def run(out, url, call=chat):
    rows = []
    document = dict(run=out.name, llm_bin=os.getenv('LLM_BIN'), rows=rows,
                    accuracy_kind='all required fact regexes present', max_tokens=16,
                    temperature=0, history='fixed', system=SYSTEM, complete=False)
    def save():
        tmp = out/'common.json.tmp'
        tmp.write_text(json.dumps(document,ensure_ascii=False,indent=2),encoding='utf-8')
        tmp.replace(out/'common.json')
    for row, body in requests_for_test():
        try:
            row.update(call(url, body))
        except Exception as e:
            document['failed_request'] = dict(row, error=repr(e))
            save()
            raise
        row['correct'] = all(re.search(pattern,row['text']) for pattern in row['facts'])
        row['exact_reference'] = row['text'] == row['expected']
        rows.append(row)
        save()
        print(row['topic'],row['turn'],round(row['ttft_ms'],2),row['kv_reason'],row['text'],flush=True)
    document.update(complete=True,summary=summarize(rows),
                    continuation=summarize([r for r in rows if r['turn']>1]))
    save()
    print(json.dumps(document['summary'], ensure_ascii=False))
    return document


def compare(paths):
    docs = [json.loads((p/'common.json' if p.is_dir() else p).read_text()) for p in paths]
    required = [r['request_sha256'] for r,_ in requests_for_test()]
    for d in docs:
        if not d['complete'] or [r['request_sha256'] for r in d['rows']] != required:
            raise ValueError('incomplete run or mismatched prompt histories')
    results = {name: dict(run=d['run'],summary=d['summary'],continuation=d['continuation'])
               for name,d in zip(('A','B','KV'),docs)}
    for name,i,j in [('A-B',0,1),('A-KV',0,2),('B-KV',1,2)]:
        pairs=list(zip(docs[i]['rows'],docs[j]['rows']))
        changed=[(a['topic'],a['turn']) for a,b in pairs if a['text']!=b['text']]
        ids=[(a,b) for a,b in pairs if a['token_ids'] is not None and b['token_ids'] is not None]
        results[name] = dict(text_equal=len(pairs)-len(changed),text_changed=changed,
            ids_checked=len(ids),ids_changed=[(a['topic'],a['turn']) for a,b in ids
            if (a['token_ids'],a['last_sample'])!=(b['token_ids'],b['last_sample'])],
            continuation_paired_ttft_delta_ms=statistics.median(
                b['ttft_ms']-a['ttft_ms'] for a,b in pairs if a['turn']>1))
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compare',nargs=3,type=Path,metavar=('A','B','KV'))
    args = parser.parse_args()
    if args.compare:
        print(json.dumps(compare(args.compare),ensure_ascii=False,indent=2))
    else:
        run(Path(os.environ['RUN_DIR']),os.getenv('LLM_URL','http://127.0.0.1:18402'))
