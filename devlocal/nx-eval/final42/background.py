"""Verify B and F32 separately against each original smoke run. Run from nx-eval."""
import argparse, hashlib, json, sys, subprocess
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from integration32.startup import check,load
from integration32.pairs33 import q,show
import matched

files={P(__file__),P('asr/noise22/test_varied.py'),P('matched.py'),P('integration32/pairs33.py')}

def digest(data):return hashlib.sha256(data).hexdigest()

def attest(root,arm):
    env, hashes=matched.identity(root,arm)
    files.update(root/f for f in ('invocation.json','env.json','sha.json'))
    path=P(load(root/'invocation.json')['app'])
    assert path.parent.name=='apps' and path.name==env.get('APP_VARIANT',arm)=={'B':'B','F32':'Edge28'}[arm]
    # Compare within each arm. Retain full paths and configuration hashes.
    return env,hashes

def background(label,arm,ref):
    d=P('runs',label); s=matched.summarize(d); meta=load(d/'invocation.json')
    assert meta['arm']==arm and meta['commands']==['noise27/probe.py'] and meta['parts']=='all'
    assert s['exit_ok'] and not s['safety_stop'] and s['min_available_MiB']>2400 and s['extra_swap_MiB']<32 and s['peak_C']<84
    assert "reaped ['llm', 'tts', 'asr', 'gw', 'probe']" in P(label+'.log').read_text()
    assert attest(d,arm)==ref
    files.update(map(P,s['sha256']))
    index=P('noise27/inputs.json');source=d/'background.jsonl';files.update([source,index,P('noise27/sentinel.pcm')])
    remote=P(meta['app']).parents[1]
    for f in ('noise27/probe.py','wire.py','paced14/voice.py','meeting10/meeting_probe.py'):
        check(P(f),load(d/'sha.json')[str(remote/f)]);files.add(P(f))
    rows=list(map(json.loads,source.read_text().splitlines())); plan=load(index)
    assert len(rows)==28 and len(plan)==len(set(x['sha'] for x in plan))==26
    for r in rows:assert 10000<r['temp_mC']<=75800 and r['available_kib']>2400*1024
    for i,tag in [(0,'sentinel_pre'),(-1,'sentinel_post')]:
        r=rows[i];assert r['passed'] and r['case']==tag and r['asr'] and r['finals'] and r['audio_bytes']>0
        check(P('noise27/sentinel.pcm'),r['input_sha256'])
    issues=[]; responses=[]
    for x,r in zip(plan,rows[1:-1]):
        f=P('noise27',x['name']+'.pcm');files.add(f);pcm=f.read_bytes()
        assert r['case']=='silence' and r['source']==x['name'] and digest(pcm)==r['input_sha256']==x['sha']
        tx=pcm+bytes(512*150)
        if r['errors'] or r['sent_pcm_sha256']!=digest(tx) or r['sent_bytes']!=len(tx):issues.append(x['name'])
        if r['asr'] or r['finals'] or r['audio_bytes']:responses.append(x['name'])
        if not r['passed'] and x['name'] not in issues+responses:issues.append(x['name'])
    return f"|[{arm}]({source.resolve().as_uri()})|26|{len(responses)}|{len(issues)}|{', '.join(responses+issues) or '—'}|{s['min_available_MiB']:.0f}|{s['peak_C']:.2f}|"

