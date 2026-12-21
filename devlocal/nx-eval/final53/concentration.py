"""Audit repeat concentration without counting transformations as independent speakers."""
import json,sys,collections,statistics
from pathlib import Path as P
from urllib.parse import urlsplit,unquote
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from final50.heard import compute,pinned,Evidence,sha,NEG
from final47.degraded import meta,MAN

def run(out):
    assert __debug__ and not out.exists(); ev=Evidence()
    for f in [__file__,'final53/pauses.py','final47/clock.py','final50/heard.py','final47/degraded.py','readback/readback.py','integration32/recognition35.py']:ev.add(f)
    files=set();plan,c,*_=meta(files); external={}
    for f in files:external[str(f)]=sha(f.read_bytes())
    mapping={v['case_id']:P(v['source']).stem for v in json.loads(MAN.read_bytes())['matrix'] if v['case_id'] in plan['extra'] and v['case_id']!=NEG}
    clocks={r['source']:r for name in ['extra49Clock','heard52PilotClock'] for r in pinned(ev,P('reports',name,'rows.json')) if not r['warmup'] and r['id']!=NEG}
    ps=pinned(ev,P('reports/pauses53/rows.json'));assert len(clocks)==len(ps)==358
    losses=[]
    for r in ps:
        t=clocks[r['source']]; assert r['fast']==t['reference']['joint1000'] and r['sha256']==t['sha256']
        if not r['fast'] or r['metrics'][1]['peak']['total']<=300:continue
        url=urlsplit(r['source']);p=P(unquote(url.path));ev.add(p,t['source_voice_sha256']);v=ev.lines(p)[int(url.fragment[1:])-1]; assert v['id']==r['id']
        losses.append(dict(arm=r['arm'],scene=r['scene'],id=v['id'],ref=v['ref'],input=v['sha256'],reply=v['reply'],pcm=t['pcm_sha256'],source=r['source'],**r['metrics'][1]['peak']))
    md=['# 回复复用对播放统计的影响','','四组计分输入按轮统计，组间存在相同录音。原条件为参考末音后一秒内持续起声且播放合格。加严时再排除任一相邻活动窗间的低能量与供音等待合计超过 300 ms 的情况。','']
    for a in ['B','F32']:
        g=[v for v in losses if v['arm']==a];x=[v for v in g if v['sample']==20880 and v['quiet']==180];md.append(f"{a} 新排除 {len(g)} 轮，共 {len({v['pcm'] for v in g})} 种回复波形。")
        if x:
            assert len({v['ref'] for v in x})==1
            top,n=collections.Counter(v['pcm'] for v in x).most_common(1)[0]; times=[v['total'] for v in x]
            md.append(f"其中 {len(x)} 轮的参考问题为“{x[0]['ref']}”，有 {len({v['input'] for v in x})} 种输入波形、{len({v['reply'] for v in x})} 种回答文字、{len({v['pcm'] for v in x})} 种回复波形。最常见回复波形出现 {n} 次。最长间隔均在第 20880 采样点对应的活动窗之后，含 180 ms 低能量，合计 {min(times):.2f}–{max(times):.2f} ms。")
        md.append('')
    rows=compute(ev,P('reports/wide41'),['extra'],['B','F32']);arms=['B','F32']; by={a:{} for a in arms}
    for r in rows:
        if r['id']==NEG:continue
        t=clocks[r['source']];assert r['play']==t['reference'] and t['sha256']==c[r['id']]['sha256']
        r.update(base=mapping[r['id']],pcm=t['pcm_sha256'],fast=r['play']['joint1000'],strict=r['input_exact'] and r['read_exact'] and r['play']['joint1000'])
        by[r['arm']][r['id']]=r
    assert len(mapping)==86 and all(set(by[a])==mapping.keys() for a in arms)
    md+=['## 附加组，按原始录音配对','','去掉单独播放的助手录音。回读仅使用各段正常结束且文字非空、来源一致的可比轮次。严格交集还要求输入转写唯一且规范化一致，播放合格，一秒内起声，回读与答复文字规范化一致。回读使用同一识别器，不能判定回复语义或自然度。各格均为 B / F32，新增和丢失按相同输入两两比较。','','|原声|条数|可比|回读编辑 / 字数（两版分列）|回读相符|原限时|原限时且回读相符|严格交集|新增 / 丢失|','|---|---:|---:|---|---:|---:|---:|---:|---:|']
    for base in [None,*dict.fromkeys(mapping.values())]:
        keys=[k for k,v in mapping.items() if base is None or v==base];ga,gb=groups=[[by[a][k] for k in keys] for a in arms]
        def count(pred):return ' / '.join(str(sum(bool(pred(r)) for r in g)) for g in groups)
        errors='，'.join('/'.join(str(sum(r['score'][k] for r in g if r['score'])) for k in ('edits','ref_chars')) for g in groups)
        change=' / '.join(str(sum(not u['strict'] and v['strict'] for u,v in zip(x,y))) for x,y in ((ga,gb),(gb,ga)))
        md.append('|'+ '|'.join([base or '全部',str(len(keys)),count(lambda r:r['score']),errors,count(lambda r:r['read_exact']),count(lambda r:r['fast']),count(lambda r:r['fast'] and r['read_exact']),count(lambda r:r['strict']),change])+'|')
    print(*md,sep='\n');out.mkdir();(out/'report.md').write_text('\n'.join(md)+'\n');(out/'rows.json').write_text(json.dumps(dict(losses=losses,extra=by),indent=1,ensure_ascii=False,allow_nan=False))
    for p in out.iterdir():ev.add(p)
    proof={**external,**ev.hashes}
    for f,h in proof.items():assert sha(P(f).read_bytes())==h,f
    (out/'checksums.json').write_text(json.dumps(proof,indent=1))
if __name__=='__main__':run(P(sys.argv[1]))
