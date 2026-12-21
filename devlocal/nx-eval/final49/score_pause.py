"""Compute the same signed timing for paired pause trials, keeping split turns in the denominator."""
from pathlib import Path as P
import sys,csv,json,statistics as st
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
import voice_report,listening14
from final47.clock import Evidence,Inputs,analyze_row,stats,sha,close
from readback import score
from final49 import pause
from final48.join import line,table,fmt

def audit(arm,d,ev,inputs,path,duplex):
    manifest,tables=voice_report.collect([(arm,d)],P('catalog.json'),P('inputs15/tails.json'),100,0)
    for f,h in manifest['sha256'].items():ev.add(f,h)
    rows=tables['rows'];score.save_csv(path,rows,list(dict.fromkeys(k for row in rows for k in row)))
    listen,_=listening14.collect(path,[])
    with path.open(encoding='utf-8-sig') as f:records=list(csv.DictReader(f))
    raw=ev.lines(d/'voice.jsonl');assert len(rows)==len(listen)==len(records)==len(raw)
    out={};notices=set()
    for r,l,v in zip(records,listen,raw):
        k=v['id'];a=analyze_row(ev,inputs,'pause',r,l,notices);x=duplex.get((arm,k))
        if not x:continue
        assert x['asr']==v['asr'] and x['source']==a['source'] and not a['warmup']
        if a['observed']:assert len(x['epochs'])==1 and close(x['first'],a['signed_file_ms']+a['reference_tail_ms'])
        if len(x['asr'])!=1 or len(x['epochs'])!=1 or (x['first'] is not None and x['first']<0):assert not a['reference']['playback']
        assert k not in out;out[k]=dict(**a,details=x)
    return out

def run(out,pilot):
    assert __debug__ and not out.exists();ev=Evidence();inputs=Inputs(ev)
    for name in [__file__,'final49/pause.py','final47/clock.py','voice_report.py','listening14.py','final48/join.py']:ev.add(name)
    if pilot:root=P('reports/duplex49Extra');batches={'B':'wide41B-extra','F32':'wide41F-extra'}
    else:root=P('reports/duplex49Pause');batches={'F32':'pause49F','P49':'pause49P'};pause.execute('verify')
    for p,h in ev.read(root/'checksums.json').items():
        if p=='../../docs/assets/degraded_manifest.json':
            assert sha(P(p).read_bytes())==h;ev.hashes[p]=h
        else:ev.add(p,h)
    data=ev.read(root/'rows.json');duplex={(r['arm'],r['id']):r for r in data};assert len(duplex)==len(data)==(6 if pilot else 44)
    keys=[r['id'] for r in data if r['arm']==next(iter(batches))];assert pilot or keys==pause.ids
    out.mkdir();groups={};doc=['# '+('补充集三个案例复核' if pilot else '中文停顿及缺音对照'),'','计时采用参考末音，未能复原干声时沿用输入。每组都保留多次转写、未答和抢答。表中合格要求单次完整交互、播放合格且在一秒内出声，末列再要求一次转写与参考一致。未判答案语义。','']+table(['分类','版本','输入','无转写','多次','抢答','错字 / 参考','转写一致','可计时','首声中位 ms','长断流','分句异常轮','播放合格','限时合格','再限转写一致'])
    for arm,label in batches.items():
        groups[arm]=audit(arm,P('runs',label),ev,inputs,out/(arm+'.csv'),duplex);assert keys==list(groups[arm])
    for title,include in [('全部',lambda k:True),('停顿',lambda k:k.startswith('gap_')),('局部缺音',lambda k:k.startswith('drop_')),('其他',lambda k:not k.startswith(('gap_','drop_')))]:
        for arm,g in groups.items():
            rows=[v for k,v in g.items() if include(k)];s=stats(rows,'reference');d=[v['details'] for v in rows]
            doc.append(line(title,arm,len(rows),sum(not v['asr'] for v in d),sum(len(v['asr'])>1 for v in d),sum((v['first'] or 0)<0 for v in d),str(sum(v['edits'] for v in d))+' / '+str(sum(v['chars'] for v in d)),sum(v['exact'] for v in d),s['n'],fmt(s['p50_ms']),sum((r['max_stall_ms'] or 0)>300 for r in rows),sum(v['fail']>0 for v in d),s['playback'],s['joint1000'],sum(r['reference']['joint1000'] and r['details']['exact'] for r in rows)))
    doc+=['',f"[双声道对照]({(root/'report.md').resolve().as_uri()})。逐条表中含撤销前的首次持续声，负值表示抢答。断流仅在可观测轮统计，差值只计双方都可计时的输入。",'']+table(['输入','转写与回复同文','输出 PCM 一致','前 / 后首次持续声 ms','计时差 ms','最长断流 ms','前 → 后转写','前 → 后端点'])
    for k in keys:
        a,b=[g[k] for g in groups.values()];assert a['sha256']==b['sha256'] and a['eos']==b['eos'];u,v=a['details'],b['details'];x,y=[r['reference']['ms'] for r in [a,b]]
        doc.append(line(k,int(u['asr']==v['asr'] and u['reply']==v['reply']),int(bool(a['pcm_sha256']) and a['pcm_sha256']==b['pcm_sha256']),fmt(u['first'])+' / '+fmt(v['first']),fmt(y-x if None not in (x,y) else None),fmt(a['max_stall_ms'])+' / '+fmt(b['max_stall_ms']),' → '.join('['+(' / '.join(r['asr']) or '无转写')+']('+r['source']+')' for r in (u,v)),' → '.join(' / '.join(map(str,r['triggers'])) for r in (u,v))))
    (out/'rows.json').write_text(json.dumps(groups,ensure_ascii=False,allow_nan=False,indent=1));(out/'report.md').write_text('\n'.join(doc)+'\n');print(*doc[:14],sep='\n')
    for f in out.iterdir():ev.add(f)
    (out/'checksums.json').write_text(json.dumps(ev.hashes,indent=1))
if __name__=='__main__':run(P(sys.argv[1]),sys.argv[2:]==['pilot'])
