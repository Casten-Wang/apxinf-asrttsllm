"""Break down the audible client wait and locate long stalls in matrix17 snapshots."""
import argparse, json, hashlib
from pathlib import Path as P
from collections import Counter
from experience16 import read,dist
from gap_audit import locate
from playout import calculate


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def partition(final,packet,onset):
    # Preserve apparent negative deltas. A server can speculate while ASR is running.
    return [final,packet-final,onset-packet]


def detail(r,q):
    src=P(r['source_path']); path=src/'voice.jsonl'
    assert digest(path)==r['source_voice_sha256']
    index=int(r['source_line']);v=json.loads(path.read_text().splitlines()[index-1])
    assert (v['tag'],v['sha256'],v['id'])==(r['tag'],r['sha256'],r['id'])
    p=calculate(src,v); assert p['pcm_sha256']==r['pcm_sha256']==q['pcm']
    for k in ['web_sustained_ms','web_underrun_ms','web_max_stall_ms','web_quiet_ms']:
        assert abs(float(r[k])-p[k])<.02
    finals=[t for t,e in v['events'] if e['type']=='asr_final']
    assert len(finals)==1 and abs(finals[0]-float(r['asr_final_ms']))<.02
    pcm=v['timeline'][0][0]; assert abs(pcm-float(r['pcm_ms']))<.02
    wait=partition(finals[0],pcm,p['web_sustained_ms'])
    lookup={round(g['pcm_offset_ms']*24):g for g in locate(v)}
    selected=[]
    for pos,duration in q['runs']['0']['gaps']:
        g=lookup[pos];assert abs(g['gap_ms']-duration)<.02
        if duration>300:selected.append(g)
    assert len(selected)==p['web_stalls_300']
    clauses=[e for t,e in v['events'] if e['type']=='tts_clause']
    return dict(id=r['id'],route=r['path'],strict=r['strict'],source=path.resolve().as_uri()+'#L'+str(index),
                wait=wait,onset=float(p['web_sustained_ms']),packet=pcm,ttfa=(v.get('metrics') or {}).get('ttfa_ms'),
                tts_first=(v.get('metrics') or {}).get('tts_first_ms'),first_attempts=clauses[0].get('attempts') if clauses else None,
                underrun=p['web_underrun_ms'],long=selected,quiet=p['web_quiet_ms'],audio_ms=v['audio_ms'])


def combine(rows):
    if not rows:return {'n':0}
    gaps=[g for r in rows for g in r['long']]
    return dict(n=len(rows), stages=[dist(r['wait'][k] for r in rows) for k in range(3)],
                **{k:dist(r[k] for r in rows) for k in ['packet','onset','ttfa','tts_first','underrun','quiet']},
                long_turns=sum(bool(r['long']) for r in rows),events=Counter(g['kind'] for g in gaps),
                long_ms=round(sum(g['gap_ms'] for g in gaps),2),stall_ms_per_sec=round(1000*sum(r['underrun'] for r in rows)/sum(r['audio_ms'] for r in rows),2),
                onset_over_1s=sum(r['onset']>1000 for r in rows),first_retry=sum((r['first_attempts'] or 0)>1 for r in rows),
                attempts_reported=sum(r['first_attempts'] is not None for r in rows))


def audit(folder):
    replay=json.loads((folder/'queue.json').read_text());out={}
    for arm,rows in read(folder,[]).items():
        scored=[r for r in rows if r['warmup']=='False'];used=[r for r in scored if r['observed']]
        queue=replay[arm]['rows'];assert [r['id'] for r in used]==[r['id'] for r in queue]
        records=[detail(r,q) for r,q in zip(used,queue)]
        out[arm]=dict(total=len(scored),rows=records,all=combine(records),strict=combine([r for r in records if r['strict']]),
                      model=combine([r for r in records if r['route']=='model']),local=combine([r for r in records if r['route'].startswith('local')]))
    return out


def write(folders,out):
    assert __debug__ and not out.exists() and len({d.name for d in folders})==len(folders)
    sections={f.name:audit(f) for f in folders}
    md=['# 用户等待与断音定位','','先按到包时间还原队列，再用原始波形复算持续首声。计分轮中有单轮持续首声的样本列入下表，含回答内容有误的样本。每组前 3 列耗时为同一批次的均值，可相加。识别定稿前还包含判停等待，模型会提前推理。分位数和各模型上报时间不可直接相加。单位为毫秒。','',
        '|场景|版本|路径|可测/计分|末帧到识别定稿|定稿到首包|首包到持续首声|持续首声均值|持续首声 P50 / P95|断流超过 300 ms 的轮数|每秒音频断流 ms|','|---|---|---|---|---|---|---|---|---|---|---|']
    incidents=[]
    for name,arms in sections.items():
        for arm,data in arms.items():
            for key,caption in [('all','全部'),('strict','严格'),('model','模型'),('local','本地')]:
                s=data[key]
                if not s['n']:continue
                times='|'.join(str(x['mean']) for x in s['stages']);o=s['onset']
                md.append(f"|{name}|{arm}|{caption}|{s['n']}/{data['total']}|{times}|{o['mean']}|{o['median']} / {o['p95']}|{s['long_turns']}|{s['stall_ms_per_sec']}|")
            for r in data['rows']:
                for g in r['long']:
                    label={'retry':'下句重试','after_cut':'上句截尾','within':'分句内','between':'分句间','unmapped':'未定位'}[g['kind']]
                    escape=lambda t:t.replace('|','｜').replace('\n',' ')[:44]
                    incidents.append(f"|{name}|{arm}|[{r['id']}]({r['source']})|{g['gap_ms']:.1f}|{label}|{g['attempts'] or '—'}|{escape(g['previous'])} → {escape(g['text'])}|")
    md+=['','## 首末活动之间的长断流','','按缺包时长严格大于 300 ms 计。上句截尾与下句重试重合时优先标记截尾。分句边界反映时间关联，未做因果归因。裸音频里的语气停顿不计入缺包。','','|场景|版本|原始记录|时长 ms|位置|当前句尝试次数|相邻文字|','|---|---|---|---|---|---|---|',*incidents]
    payload=json.dumps(sections,ensure_ascii=False,indent=1,allow_nan=False)
    out.mkdir(parents=True);(out/'waits.json').write_text(payload)
    (out/'report.md').write_text('\n'.join(md)+'\n')
    files=[P(__file__),*(f/n for f in folders for n in ('rows.csv','queue.json')),out/'report.md',out/'waits.json']
    (out/'checksums.json').write_text(json.dumps({str(p):digest(p) for p in files},indent=1))

if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('scenarios',type=P,nargs='+');a.add_argument('--out',type=P,required=True);opts=a.parse_args();write(opts.scenarios,opts.out)
