# coding: utf-8
"""Partition measured starvation at exact PCM offsets, with an independent activity mask."""
from pathlib import Path as P
import sys,csv,json,wave,hashlib,statistics as st
from collections import defaultdict,Counter
import numpy as np
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from integration32.startup import load,check
from gap_audit import locate
from review31.joint import read
from readback.score import norm,distance

def measure(raw,row,r,trace,files):
    path=P(row['source_path'])/(raw['tag']+'.wav');files.add(path)
    with wave.open(str(path)) as w:
        assert (w.getnchannels(),w.getframerate(),w.getsampwidth())==(1,24000,2)
        data=w.readframes(w.getnframes())
    assert hashlib.sha256(data).hexdigest()==row['pcm_sha256']==trace['pcm']==r['pcm_sha256']
    pcm=np.frombuffer(data,dtype='<i2').astype(float)/32768
    assert len(data)==sum(n for _,_,n in raw['timeline'])
    cs=[e for _,e in raw['events'] if e['type']=='tts_clause']; ends=np.cumsum([round(c['audio_ms']*24) for c in cs]).tolist()
    mapped=bool(ends and ends[-1]==len(pcm) and all(c['audio_ms']>0 for c in cs))
    gaps={round(g['pcm_offset_ms']*24):g for g in locate(raw)}; parts=Counter();details=[]
    for off,ms in trace['runs']['0']['gaps']:
        g=gaps[off];assert abs(ms-g['gap_ms'])<.01
        part='unknown' if not mapped else 'inside' if off not in ends else 'first' if off==ends[0] else 'later'
        parts[part]+=ms;details.append(dict(part=part,**g))
    assert abs(sum(parts.values())-r['web_underrun_ms'])<.01
    # Measure acoustic pause using the last/first active 10 ms window entirely inside each clause.
    pause=None;native=None
    if mapped and len(cs)>1:
        i,j=ends[:2]; a=pcm[i%240:i];b=pcm[i:i+(j-i)//240*240]
        def active(x):return np.flatnonzero((x.reshape(-1,240)**2).mean(axis=1)>.01**2)
        x,y=active(a),active(b)
        if len(x) and len(y):
            native=int((len(a)//240-x[-1]-1+y[0])*10)
            pause=native+sum(g['gap_ms'] for g in details if i-(len(a)//240-x[-1])*240<round(g['pcm_offset_ms']*24)<=i+y[0]*240)
    return dict(mapped=mapped,clauses=len(cs),first_ms=parts['first'] if mapped and len(cs)>1 else None,native_ms=native,pause_ms=pause,parts=dict(parts),gaps=details,retries=sum(max(0,c.get('attempts',1)-1) for c in cs),cuts=sum(bool(c.get('tail_cut')) for c in cs),failures=sum(bool(c.get('failed')) for c in cs))

def main(root,out):
    assert __debug__ and not out.exists();files={P(__file__),root/'proof.json',P('review31/joint.py'),P('gap_audit.py'),P('readback/score.py')}
    for f,h in load(root/'proof.json').items():check(P(f),h)
    allrows=[];summary=[];hard=[];readbacks=[];sources={}
    for case in load(root/'joint/rows.json'):
        d=root/case;groups=read(d);audio=load(d/'listening.json');q=load(d/'queue.json')
        with (d/'rows.csv').open(encoding='utf-8-sig') as f: rows=list(csv.DictReader(f))
        assert len(rows)==len(audio)
        for arm,group in groups.items():
            seq=[];known=[];trace={x['id']:x for x in q[arm]['rows']};assert len(trace)==len(q[arm]['rows'])
            for row,r in zip(rows,audio):
                if row['label']!=arm or row['warmup']=='True':continue
                k=(r['id'],r['sha256'],r['eos']);item=group[k]; p=P(row['source_path'])/'voice.jsonl';files.add(p)
                if p not in sources:sources[p]=list(map(json.loads,p.read_text().splitlines()))
                raw=sources[p][int(row['source_line'])-1];assert raw['tag']==row['tag'] and raw['id']==r['id']
                z=dict(scenario=case,arm=arm,**item,readback=r['readback'],edits=r['edits'],input_exact=len(r['asr'])==1 and bool(norm(r['reference'])) and norm(r['reference'])==norm(r['asr'][0]))
                if r['heard'] is not None and norm(r['reply']):
                    assert distance(norm(r['reply']),norm(r['heard']))==r['edits'];known.append(z)
                if item['observed']:
                    z.update(measure(raw,row,r,trace[r['id']],files));seq.append(z)
                allrows.append(z)
            assert len(seq)==len(trace);agg=Counter()
            for z in seq:agg.update(z['parts'])
            assert abs(sum(agg.values())-q[arm]['summary']['0']['sum_gap_ms'])<.011
            first=[z['first_ms'] for z in seq if z['first_ms'] is not None];pauses=[z['pause_ms'] for z in seq if z['pause_ms'] is not None]
            stats=lambda a:'—' if not a else f'{st.mean(a):.0f} / {max(a):.0f}'
            summary.append(f"|{case}|{arm}|{len(seq)}/{len(group)}|{len(first)}|{sum(t>0 for t in first)} / {sum(t>300 for t in first)}|{stats(first)}|{len(pauses)}|{stats(pauses)}|"+' / '.join(str(round(agg[k])) for k in ('first','later','inside','unknown'))+'|'+' / '.join(str(sum(z[k] for z in seq)) for k in ('retries','cuts','failures'))+'|')
            if known:
                match=[z for z in known if z['edits']==0];ok=[z for z in match if z['ok']];both=[z for z in ok if z['input_exact']]
                readbacks.append(f'|{case}|{arm}|{len(group)}|{len(known)}|{len(match)}|{len(ok)}|{len(both)}|{sum(z["within"][1] for z in both)}|')
            for z in sorted(seq,key=lambda z:z['max_gap'],reverse=True)[:3]:
                if z['max_gap']<=300:continue
                g=max(z['gaps'],key=lambda g:g['gap_ms']);txt=g['text'].replace('|','／').replace('\n',' ')[:32]
                hard.append(f"|{case}|{arm}|[{z['id']}]({z['source']})|{g['gap_ms']:.0f}|{g['part']}|{g['attempts']}|{txt}|")
    md=[
        '# 首句与后续供音检查',
        '', '使用实收到包时刻重建排播。仅计第一与最后活动窗间的供给中断。首个边界要求分句非空、长度总和与 PCM 严格相等，且至少两段。分段由网关确定，可能是半句。无断流按零计。首段末尾及次段开始各按 10 ms 窗检查，满幅 1% RMS 以上为活动。两段都有活动才报告间隔，包含原生静音及其间的断供。全表时间为 ms。', '', '|场景|版本|可观测/计划|首个边界可测|断供轮 / 超300轮|边界断供均值 / 最大|间隔可测|活动间隔均值 / 最大|累计断供 首个 / 后续 / 句内 / 未定位|额外尝试 / 截尾 / 失败分句|','|---|---|---|---|---|---|---|---|---|---|',*summary,
        '','## 文字与播放交集','','回读使用 B 识别器，忽略标点、大小写和空白。回读与回复逐字匹配是严格筛查，数字读法、同音字、URL 提示都会影响结果。输入一致要求只转写一次。无回复、无回读和失败都留在计划分母。此表无法判断语义正确或主观自然度。',
        '', '|场景|版本|计划|有回读和回复|回读一致|再要求播放合格|再要求输入一致|再要求一秒内起声|','|---|---|---|---|---|---|---|---|',*readbacks,
        '','## 每组最长断流的三轮','','仅列超过 300 ms 的轮次。first、later、inside 和 unknown 分别指首个分句边界、后续边界、分句内部和未定位。尝试次数与断流同时出现无法证明因果。','','|场景|版本|输入|断供 ms|位置|该段尝试次数|相关分句|','|---|---|---|---|---|---|---|',*hard]
    out.mkdir();(out/'report.md').write_text('\n'.join(md)+'\n');(out/'rows.json').write_text(json.dumps(allrows,ensure_ascii=False,allow_nan=False,indent=1));files.update(out.iterdir());(out/'checksums.json').write_text(json.dumps({str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(files)},indent=1));print(*summary,*readbacks,
        sep='\n')
if __name__=='__main__':main(*map(P,sys.argv[1:]))
