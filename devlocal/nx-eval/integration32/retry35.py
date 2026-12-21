"""Audit same-arm direct and routed audio. Export original PCM with a WAV header."""
import collections,hashlib,json,sys,wave
from pathlib import Path as P
from startup import load,check

def write_audio(r,path):
    src=P(r['pcm']);check(src,r['sha256']);pcm=src.read_bytes()
    assert len(pcm)==2*r['samples']
    with wave.open(str(path),'wb') as w:
        w.setparams((1,2,24000,0,'NONE','not compressed'));w.writeframes(pcm)
    with wave.open(str(path),'rb') as w:assert w.readframes(w.getnframes())==pcm
    return path.resolve().as_uri()

def main(d,c,out):
    assert __debug__ and not out.exists()
    x=load(d/'details.json');y=load(c/'audit.json');assert not y['notes'] and y['mode']=='holdout'
    for m in [load(d/'checksums.json'),y['sha256']]:
        for f,h in m.items():check(P(f),h)
    direct=x['groups'];items=[];headers=[];details=[];files={P(__file__),d/'checksums.json',c/'audit.json',d/'details.json'}
    base={r['key']:r for r in direct['B']['rows']};assert len(base)==48
    arms={};sources={}
    for r in y['rows']:
        label=r['run'];arms.setdefault(label,{})
        assert r['key'] not in arms[label] and r['valid'] and r['recorded']==1
        arms[label][r['key']]=r
        if label not in sources:sources[label]=load(P('runs',label,'invocation.json'))['arm']
    out.mkdir();audio=out/'wav';audio.mkdir()
    for label,rows in arms.items():
        arm=sources[label];assert rows.keys()==base.keys();same=arm in direct
        control={r['key']:r for r in direct[arm]['rows']} if same else base
        stats=collections.Counter()
        for key,r in rows.items():
            u=control[key];assert r['text']==u['text']==base[key]['text'] and r['spoken']==u['spoken']
            for a in (u,r):check(P(a['pcm']),a['sha256'])
            if same:assert load(P('runs',u['run'],'invocation.json'))['arm']==arm
            s=r['spoken_score'];usable=r['eligible'];fast=usable and r['web_max_stall_ms']<=300 and r['web_sustained_ms']<=1000
            exact=s is not None and s['edits']==0;missing=bool(s and (s['missing_sentences'] or s['dropped_spans']))
            recovered=not u['eligible'] and usable;status='未知' if not r['meta_known'] else ('失败' if r['failed'] else '截尾' if r['tail_cut'] else '正常')
            stats.update({'eligible':usable,'unknown':s is None,'exact':exact,'missing':missing,'fast':fast,'both':fast and exact,'direct_bad':not u['eligible'],'recovered':recovered,'rec_exact':recovered and exact,'lost':u['eligible'] and not usable})
            items.append(dict(arm=arm,key=key,matched=same,direct=u['run'],gateway=label,eligible=usable,fast=fast,score=s,heard=r['heard'],status=status,recovered=recovered if same else None))
            if not u['eligible'] or not usable or r['retries'] or missing or s is None:
                links=[]
                for a in ([u,r] if same else [r]):
                    p=audio/(a['run']+'-'+key+'.wav');links.append(f"[{a['run']}]({write_audio(a,p)})");files.add(p)
                def fmt(t):return '—' if t is None else str(round(t))
                details.append('|'+ '|'.join([arm,key,' / '.join(links),('可用' if u['eligible'] else '异常') if same else '—',status,fmt(r['retries']),fmt(r['web_sustained_ms']),r['spoken'],r['heard'] or '—',str(s['edits']) if s else '未知'])+'|')
        keys='eligible unknown exact missing fast both direct_bad recovered rec_exact lost'.split();headers.append('|'+arm+'|'+'|'.join(str(stats[k]) if same or i<6 else '—' for i,k in enumerate(keys))+'|')
    md=['# 同一组 48 句的直连与网关合成',
        '','所有列均为句数。网关可用表示可持续出声且没有可见异常，A 的分句状态未知。回读一致按预定读法规范化后零编辑统计，回读未结束保留未知。缺段仅按回读缺句或连续缺字标记筛查。限时指从网关开始合成到模拟网页持续声 ≤1 秒、可用且无超过 300 ms 的断流。',
        '', '直连与网关分批测量，后四列只对相同版本统计。网关可以改写标点、裁剪、重试和缓冲，不能将差异全部归因于重试。音频链接为原始 PCM 加 WAV 文件头，未插入到包等待。回读可能有同音、转写或数字归一化错误。',
        '', '|版本|网关可用|回读未知|回读一致|疑似缺段|限时通过|限时且一致|直连异常|其中网关可用|其中也回读一致|直连可用转网关异常|','|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|',*headers,'','## 异常、重试或疑似漏读的原音',
        '','CapP 未测同版直连，附上 B 直连异常的对应句供复查。',
        '','|版本|句子编号|原音|直连|网关状态|重试数|网关持续声 ms|预定读法|网关回读|编辑数|','|---|---|---|---|---|---:|---:|---|---|---:|',*details]
    (out/'report.md').write_text('\n'.join(md)+'\n');(out/'rows.json').write_text(json.dumps(items,ensure_ascii=False,indent=1));files.update([out/'rows.json',out/'report.md']);(out/'checksums.json').write_text(json.dumps({str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(files)},indent=1));print(*headers,sep='\n')
if __name__=='__main__':main(*map(P,sys.argv[1:]))
