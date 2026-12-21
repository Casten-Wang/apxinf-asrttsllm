"""Compare all gateway outputs including failures, using independently archived timelines."""
import argparse,hashlib,json,wave
from pathlib import Path as P
from listen_playback import render
from resources import summarize


def sha(data):return hashlib.sha256(data).hexdigest()
def load(path):return json.loads(path.read_bytes())
def num(v):return '—' if v is None else str(round(v))
def link(title,path):return f'[{title}]({path.resolve().as_uri()})'

def tracks(r,raw,pcm):
    assert r['valid'] and raw['key']==r['key'] and raw['sha256']==r['sha256']==sha(pcm)
    assert raw['samples']==r['samples']==len(pcm)//2 and len(pcm)%2==0
    assert len(raw['arrivals_ms'])==len(raw['packet_samples'])
    if not pcm:
        assert not raw['packet_samples']
        return {}
    timeline=[(t,1,n*2) for t,n in zip(raw['arrivals_ms'],raw['packet_samples'])]
    playback,start,gaps=render(timeline,pcm)
    assert start==0 and [list(g) for g in gaps]==r['web_gaps']
    assert abs(len(playback)/48-r['web_end_ms'])<=1.01/24
    return {'原音':pcm,'排播':playback}

def wav(path,data):
    with wave.open(str(path),'wb') as w:
        w.setparams((1,2,24000,0,'NONE','not compressed'))
        w.writeframes(data)
    with wave.open(str(path)) as w:
        assert w.getparams()[:4]==(1,2,24000,len(data)//2) and w.readframes(w.getnframes())==data
    return sha(path.read_bytes())

def tally(rows):
    def timely(r,limit):
        return r['eligible'] and r.get('web_sustained_ms') is not None and r['web_sustained_ms']<=limit
    return [len(rows),sum(r['observed_failure'] for r in rows),sum(not r['meta_known'] for r in rows),
        *(sum(timely(r,t) for r in rows) for t in (350,500,1000)),
        sum(timely(r,1000) and r['web_max_stall_ms']<=300 for r in rows)]

def make(audit,out):
    assert __debug__
    doc=load(audit);assert doc['web_delay_ms']==20 and doc['samples_per_second']==24000
    for k,v in doc['sha256'].items():assert sha(P(k).read_bytes())==v,k
    expect={'holdout':48,'dev':24}[doc['mode']];groups={};names={};ref=None;files={}
    md=['# 网关单句同文复听','','计时从调用合成开始，含网关静音重试。每次起播或断供后加 20 ms。原音仅串联分包，排播音轨包含等待和断流。未经过上游模型、浏览器、声卡或麦克风。全部样本保留原始增益，空输出不补造音频。','',
        '下表各时限为探索性观察点。分母含全部计划句。达标计数要求无可见异常且在时限内持续起音。末列再要求首末活动窗间每次断流均不超过 300 ms。未报告完成状态的版本仍可能漏字，回读也会出错，不能将达标视为读全。','',
        '|版本|总数|可见异常|状态未知|≤350 ms|≤500 ms|≤1 s|≤1 s 且无长断流|','|---|---|---|---|---|---|---|---|']
    for run in doc['runs']:
        rows=[r for r in doc['rows'] if r['run']==run]; root=P('runs',run); data=load(root/'results.json')
        meta=load(root/'invocation.json'); arm=meta['arm']; names[run]=arm
        assert meta['parts']=='tts' and meta['commands']==['tts/thermal.py '+doc['mode']]
        s=summarize(root);assert s['exit_ok'] and not s['safety_stop'] and s['peak_C']<84 and s['min_available_MiB']>6500 and s['extra_swap_MiB']<32
        assert "reaped ['tts', 'probe']" in P(run+'.log').read_text()
        pace=list(map(json.loads,(root/'thermal.jsonl').read_text().splitlines()))
        assert [t['index'] for t in pace]==list(range(1,expect+1)) and all(10000<t['start_mC']<=75800 for t in pace)
        assert len(rows)==len(data['rows'])==len(data['texts'])==expect
        texts=[(r['key'],r['text']) for r in rows];assert texts==list(data['texts'].items())
        if ref is None:ref=texts
        assert texts==ref
        for i,(r,raw) in enumerate(zip(rows,data['rows'])):
            assert r['row_index']==i and P(r['source'])==(root/'results.json').resolve()
            pcm=root/'pcm'/(r['key']+'_0.pcm');assert pcm.resolve()==P(r['pcm'])
            groups.setdefault(i,[]).append((r,tracks(r,raw,pcm.read_bytes())))
        md.append('|'+link(arm,root/'invocation.json')+'|'+'|'.join(map(str,tally(rows)))+'|')
        for f in [root/'thermal.jsonl',root/'memory.tsv',P(run+'.log')]:files[str(f.resolve())]=sha(f.read_bytes())
    assert groups
    out.mkdir(parents=True,exist_ok=False)
    md+=['','优先列出存在可见异常的句子，其余按任一版本最严重的单次断流排序。持续起音和最长断流以毫秒计，按未取整值判定。未提供回读时留空。','']
    def rank(k):return max((int(r['observed_failure']),r.get('web_max_stall_ms') or 0) for r,_ in groups[k])
    for i in sorted(groups,key=rank,reverse=True):
        key,text=ref[i];md+=[f'## {key} · {text}','','|版本|音轨|持续起音|最长断流|尝试|观察|同系 ASR 回读|','|---|---|---|---|---|---|---|']
        for j,(r,buffers) in enumerate(groups[i]):
            links=[]
            for t,(kind,pcm) in enumerate(buffers.items()):
                path=out/f'{i+1:02d}-{j+1}-{t}.wav';files[str(path.resolve())]=wav(path,pcm);links.append(link(kind,path))
            notes='、'.join(r['flags']) or '未见异常';heard=r['heard'] if r['heard'] is not None else '—'
            md.append(f"|{names[r['run']]}|{' · '.join(links) or '空输出'}|{num(r.get('web_sustained_ms'))}|{num(r.get('web_max_stall_ms'))}|{r['gateway'].get('attempts','—')}|{notes}|{heard.replace('|','／')}|")
        md.append('')
    idx=out/'index.md';idx.write_text('\n'.join(md))
    for f in [idx,audit,P(__file__),P('listen_playback.py'),P('playout.py')]:files[str(f.resolve())]=sha(f.read_bytes())
    (out/'sha256.json').write_text(json.dumps(files,ensure_ascii=False,indent=1))
    print(idx,len(groups),'sentences',sum(k.endswith('.wav') for k in files),'tracks')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('audit',type=P);p.add_argument('out',type=P);a=p.parse_args();make(a.audit,a.out)
