"""Offline fixed 48 sentence TTS comparison with common eligibility and PCM checks."""
import argparse, json, math, statistics, hashlib, sys
from pathlib import Path as P
from unittest.mock import patch
from resources import summarize
from tts.clauses_audit import audit as a


def load(f): return json.loads(f.read_bytes())
def sha(f): return hashlib.sha256(f.read_bytes()).hexdigest()
def dist(v):
    data=sorted(v)
    return [round(statistics.median(data),2),round(data[math.ceil(.95*len(data))-1],2)] if data else [None,None]
def pair(v): return ' / '.join('—' if x is None else str(x) for x in v)
def pct(x): return '—' if x is None else f'{100*x:.2f}%'


def collect(arm,index,files):
    folder=P('runs','hold08'+arm); inv=load(folder/'invocation.json'); hashes=load(folder/'sha.json')
    assert (inv['arm'],inv['parts'],inv['commands'])==(arm,'tts',['tts/thermal.py direct'])
    root=P(inv['app']).parents[1]; env=load(folder/'env.json'); lib=env['TTS_LIB_DIR']+'/apxinf_py.so'
    for f in ['tts/thermal.py','tts/heldout.py','tts/tts_probe.py','tts/clause_eval.py',str(P(inv['app']).relative_to(root)/'workers/qwen3_tts_server.py')]:
        assert hashes[str(root/f)]==sha(P(f)),f
    health=summarize(folder);log=P(folder.name+'.log')
    assert health['exit_ok'] and not health['safety_stop'] and health['peak_C']<84 and health['min_available_MiB']>6500 and health['extra_swap_MiB']<32
    assert "reaped ['tts', 'probe']" in log.read_text()
    pace=list(map(json.loads,(folder/'thermal.jsonl').read_text().splitlines()))
    assert [r['index'] for r in pace]==list(range(1,49)) and all(10000<r['start_mC']<=75800 for r in pace)
    files.update([log,*[p for p in folder.iterdir() if p.is_file()]])
    with patch.dict(sys.modules,readback_report=a.rb): report=a.heldout.audit(folder,[])
    assert report['overall']['captured']==report['attempts']==48
    raw=load(folder/'results.json')['rows'];rows=report['rows']
    for r,item in zip(rows,raw):
        assert r['valid'] and r['key']==item['key'] and r['sha256']==item['sha256']
        pcm=P(r['pcm']);files.add(pcm);x,metrics=a.validate(pcm,item)
        r.update(metrics);r['silent']=not r['active5_ms']; r['eligible']=bool(r['complete'] is True and r['active10_ms']>=100 and r['web_sustained_ms'] is not None)
        a.attach(r,index,x)
    return dict(rows=rows,health=health,library=hashes[lib],model=env['TTS_MODEL_DIR'],voice=env['TTS_VOICEPACK'])


def summary(rows):
    good=[r for r in rows if r['eligible']]
    return dict(n=len(rows),active_complete=len(good),incomplete=sum(r['complete'] is False for r in rows),unknown=sum(r['complete'] is None for r in rows),
        silent=sum(r['silent'] for r in rows),first=dist(r['first_ms'] for r in rows),onset=dist(r['web_sustained_ms'] for r in good),
        gaps=sum(r['web_max_stall_ms']>300 for r in good),rtf=round(sum(r['total_ms'] for r in good)/sum(r['audio_ms'] for r in good),5) if good else None,
        rb_ok=sum(r['rb_status']=='ok' for r in rows),literal=a.scores(rows,'literal'),spoken=a.scores(rows,'spoken'))


def main(out,arms,rb):
    assert __debug__ and len(set(arms))==len(arms) and len(arms)>=2
    files={P(__file__),P(a.__file__),P(a.rb.__file__),P(a.heldout.__file__),P(a.tts_probe.__file__)}
    if rb:
        h=summarize(rb);assert h['exit_ok'] and not h['safety_stop'] and h['peak_C']<84 and h['min_available_MiB']>7500 and h['extra_swap_MiB']<32
        inv=load(rb/'invocation.json');args=inv['commands'][0].split();assert inv['arm']=='B' and inv['parts']=='asr' and args[0]=='readback/readback.py' and args[1::2]==['--tts']*len(arms) and sorted(args[2::2])==sorted('runs/hold08'+k for k in arms)
        assert load(rb/'readback_summary.json')['script_sha256']==sha(P(a.decoder.__file__))
        key=load(rb/'env.json')['ASR_SO_DIR']+'/apxinf_py.so';assert load(rb/'sha.json')[key]==load(P('runs/fitB03/sha.json'))[key]
        assert "reaped ['asr', 'probe']" in P(rb.name+'.log').read_text()
        files.update([P(rb.name+'.log'),*[p for p in rb.iterdir() if p.is_file()]])
    index=a.rb.readbacks([rb] if rb else [],[]);groups={arm:collect(arm,index,files) for arm in arms}
    assert len({(g['model'],g['voice']) for g in groups.values()})==1
    md=['# 直连 TTS 同文对照','','每版同序各 48 句，单次直连，无网关重试。首包取全部，持续首声、加权实时率与长断流只统计终态正常、活动满 100 毫秒且能持续出声的录音。首声从发送文本到按分包重建的持续出声，首次及断供后加 20 毫秒。两列时间为 P50 / P95 毫秒。T23 是独立的合成配置。','',
        '|版本|可用/48|未完成 / 未知|无 5 ms 活动|首包|持续首声|加权 RTF|长断流 >300 ms|回读成功|字面 / 预定读法 CER|','|---|---|---|---|---|---|---|---|---|---|']
    for arm,g in groups.items():
        s=g['summary']=summary(g['rows']);g['categories']={c:summary([r for r in g['rows'] if r['category']==c]) for c in dict.fromkeys(r['category'] for r in g['rows'])}
        md.append(f"|{arm}|{s['active_complete']}|{s['incomplete']} / {s['unknown']}|{s['silent']}|{pair(s['first'])}|{pair(s['onset'])}|{s['rtf']}|{s['gaps']}|{s['rb_ok']}|{pct(s['literal']['full_cer'])} / {pct(s['spoken']['full_cer'])}|")
    md+=['','无活动录音计整句删除，回读异常的有声录音保留未知。任一项未知则不报全量 CER。回读沿用 B 的识别器，只作筛查。','','## 同文配对','','差值为右减左。配对按两端均可用的句子取中位数和 P95，波形相同与终态变化按全部 48 句计。','','|版本|配对数|首声差 ms|总耗时差 ms|PCM 相同|可用变不可用|不可用变可用|','|---|---|---|---|---|---|---|']
    pairs={}
    for l,r in a.combinations(arms,2):
        both=list(zip(groups[l]['rows'],groups[r]['rows']));assert len(both)==48 and all(x['key']==y['key'] and x['text']==y['text'] for x,y in both)
        ok=[(x,y) for x,y in both if x['eligible'] and y['eligible']];key=l+' → '+r
        s=pairs[key]=dict(n=len(ok),same_pcm=sum(x['sha256']==y['sha256'] for x,y in both),lost=[x['key'] for x,y in both if x['eligible'] and not y['eligible']],gained=[x['key'] for x,y in both if y['eligible'] and not x['eligible']],**{k:dist(y[k]-x[k] for x,y in ok) for k in ('web_sustained_ms','total_ms','rtf')})
        md.append(f"|{key}|{s['n']}|{pair(s['web_sustained_ms'])}|{pair(s['total_ms'])}|{s['same_pcm']}|{len(s['lost'])}|{len(s['gained'])}|")
    md+=['','## 未通过完成或活动检查的句子','']
    for k,g in groups.items():md.append('- '+k+'　'+'、'.join(r['key'] for r in g['rows'] if not r['eligible']))
    out.mkdir(parents=True,exist_ok=False)
    (out/'report.md').write_text('\n'.join(md)+'\n');(out/'details.json').write_text(json.dumps(dict(groups=groups,pairs=pairs),ensure_ascii=False,indent=1,allow_nan=False))
    files.update(out.iterdir());(out/'checksums.json').write_text(json.dumps({str(f):sha(f) for f in sorted(files)},indent=1))
    print('\n'.join(md[:18]))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('out',type=P);p.add_argument('arms',nargs='+',choices=['A','B','T23']);p.add_argument('--rb',type=P);args=p.parse_args();main(args.out,args.arms,args.rb)
