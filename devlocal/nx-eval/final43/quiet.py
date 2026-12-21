"""Recheck both quiet-prefix experiments, including full-window playout and readback."""
import sys,csv,json,statistics as st
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from final42 import sound as s
from audit42 import correct as a
from integration37 import quiet as q

def main(out):
    assert __debug__ and not out.exists()
    ev=a.Evidence();ev.add(__file__);ev.add(a.__file__);ev.add(q.__file__)
    root=P('reports/quiet43Input');manifest=ev.read(root/'checksums.json')
    for f,h in manifest.items(): ev.add(f,h)
    assert str(root/'details.json') in manifest
    d=ev.read(root/'details.json'); groups=[]; rows=d['rows']; pairs=d['pairs']
    assert len(pairs)==48 and len(rows)==96
    md=['# 静音重试复核','','每版 48 句。按完整活动窗复核持续首声，合格要求在一秒内起声且无单次超过 300 ms 的断流。首声从文本提交计时。两版回读相同仍可能读错。','','|版本|首声 P50 / P95，ms|合格|回读符合|复算改变首声|','|---|---|---|---|---|']
    for i,arm in enumerate(['C11','Q17']):
        g=rows[48*i:48*(i+1)];raw=ev.read(P('runs',g[0]['run'],'results.json'))['rows'];assert len(raw)==48
        assert all(x['key']==y['key']==p['key'] and x['run'].endswith(arm) for x,y,p in zip(g,raw,pairs))
        v=[s.verify(r,u) for r,u in zip(g,raw)];groups.append(v);assert all(r['eligible'] for r in v)
        md.append(f"|{arm}|{s.pair(s.dist(r['onset'] for r in v))}|{sum(r['fast'] for r in v)}|{sum(r['exact'] for r in v)}|{sum(r['changed'] for r in v)}|")
    for u,v,p in zip(*groups,pairs):
        assert u['sha']==v['sha']==p['pcm'] and u['heard']==v['heard'] and u['heard'] and u['retries']==v['retries']
    for name,cond in [('触发',True),('其余',False),('全部',None)]:
        sub=[v['onset']-u['onset'] for u,v,p in zip(*groups,pairs) if cond is None or p['hit']==cond]
        md.extend(['',f"{name} {len(sub)} 句，Q17 减 C11 逐句首声差中位数 {st.median(sub):+.2f} ms。"])
    src=P('reports/fitQuiet37/rows.csv');ev.add(src);smoke={}
    with src.open(encoding='utf-8-sig') as f:tab=list(csv.DictReader(f))
    md+=['','## F32 与移植该策略后 F37 的整机准入','','固定顺序的六条启动检查，每版各一遍。用户首声从末音计时。未作独立留出验收。识别、文本和输出 PCM 逐条相同。','','|输入|F32 首声 ms|F37 首声 ms|F32 最长断流 ms|F37 最长断流 ms|','|---|---|---|---|---|']
    for arm in ('F32','F37'):
        raw,_=q.verify(arm); sub=[r for r in tab if r['label']==arm];assert len(sub)==len(raw)==6
        for f in P('runs','fit'+arm).iterdir():
            if f.is_file():ev.add(f)
        ev.add(f'fit{arm}.log');ev.add(arm+'.json')
        for v,r in zip(raw,sub):
            assert r['id']==v['id'] and r['sha256']==v['sha256'] and r['source_voice_sha256']==ev.add(P(r['source_path'])/'voice.jsonl')
            old,new,worst,_=a.replay(ev,r,v);smoke[arm,v['id']]=(new+float(r['tail_ms']),worst,v['asr'],v['reply'],r['pcm_sha256'])
    for tag in q.ids:
        u,v=[smoke[arm,tag] for arm in ['F32','F37']];assert u[2:]==v[2:];md.append(f'|{tag}|{u[0]:.2f}|{v[0]:.2f}|{u[1]:.2f}|{v[1]:.2f}|')
    for f in s.files: ev.add(f)
    out.mkdir();(out/'report.md').write_text('\n'.join(md)+'\n');(out/'rows.json').write_text(json.dumps(groups,ensure_ascii=False,allow_nan=False,indent=1))
    for f in out.iterdir():ev.add(f)
    (out/'checksums.json').write_text(json.dumps(ev.hashes,indent=1));print(*md,sep='\n')
if __name__=='__main__':main(P(sys.argv[1]))
