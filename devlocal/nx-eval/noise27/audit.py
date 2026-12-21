"""Verify gateway inputs, program identity, positive sentinels and negative responses."""
import asyncio, hashlib, json, sys, argparse
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from matrix17 import FIT, matched, save
from noise27.probe import inputs,sha

def paired():
    a,b=matched.identity(P('runs',FIT['C11']),'C11')
    c,d=matched.identity(P('runs/fitN26v'),'N26v')
    assert {k for k in a.keys()|c.keys() if a.get(k)!=c.get(k)}=={'APP_VARIANT','QWEN3_ASR_PY_ROOT','EDGE_MODULATED_VOICE'}
    assert c['EDGE_MODULATED_VOICE']=='1' and c['APP_VARIANT']=='Noise26' and a['APP_VARIANT']=='Interrupt'
    assert a['QWEN3_ASR_PY_ROOT'].replace('/Interrupt/','/Noise26/')==c['QWEN3_ASR_PY_ROOT']
    def common(files):return {k.replace('/Noise26/','/Interrupt/'):v for k,v in files.items() if not k.endswith(('/C11.json','/N26v.json','/gateway/session_orchestrator.py'))}
    assert common(b)==common(d)
    assert sha(P('apps/Noise26/gateway/session_orchestrator.py').read_bytes())=='5f045f9fadd2a75ae88f059e1e0c64ad00508adca55e07fd323777f5d9a7d9ea'

async def verify(arm,fit,label):
    folder=P('runs',label)
    assert matched.identity(folder,arm)==matched.identity(P('runs',fit),arm)
    inv=json.loads((folder/'invocation.json').read_text());assert (inv['arm'],inv['parts'],inv['commands'])==(arm,'all',['noise27/probe.py'])
    hashes=json.loads((folder/'sha.json').read_text())
    for script in ('noise27/probe.py','paced14/voice.py','meeting10/meeting_probe.py'):
        assert sha(P(script).read_bytes())==hashes[str(P(inv['app']).parents[1]/script)]
    s=matched.summarize(folder)
    assert s['exit_ok'] and not s['safety_stop'] and s['peak_C']<84 and s['min_available_MiB']>2400 and s['extra_swap_MiB']<32
    assert "reaped ['llm', 'tts', 'asr', 'gw', 'probe']" in P(label+'.log').read_text()
    rows=list(map(json.loads,(folder/'background.jsonl').read_text().splitlines()));expected=list(inputs())
    assert len(rows)==len(expected)==28
    for r,p in zip(rows,expected):
        assert all(r[k]==p.row[k] for k in ('case','source','ref','input_bytes','input_sha256'))
        assert r['events'][0]['type']=='ready' and 10000<r['temp_mC']<=75800 and r['available_kib']>2400*1024
        if r['case']!='silence':
            assert r['passed'] and r['asr_exact'] and r['audible_packets'] and len(r['finals'])==1
            continue
        assert r['sent_pcm_sha256']==sha(p.data+bytes(512*150)) and r['sent_bytes']==len(p.data)+512*150
        assert r['tail_end_ms']-r['input_end_ms']>2350
        assert not set(r['errors'])-{'audio_leak','response_to_silence','failed_clause','unexpected_barge'}
        assert r['passed']==(not r['errors'])
    return dict(label=label,heard=[r['source'] for r in rows[1:-1] if r['audible_packets']],asr=[r['source'] for r in rows[1:-1] if r['asr']],issues=[r['source'] for r in rows[1:-1] if not r['passed']],n=len(rows)-2,peak_C=s['peak_C'],min_MiB=s['min_available_MiB'],swap=s['extra_swap_MiB'])

if __name__=='__main__':
    assert __debug__
    p=argparse.ArgumentParser();p.add_argument('--base',default='bg27C');p.add_argument('--candidate',default='bg27N');p.add_argument('--out',type=P,required=True);args=p.parse_args()
    paired()
    results={arm:asyncio.run(verify(arm,fit,label)) for arm,fit,label in [('C11',FIT['C11'],args.base),('N26v','fitN26v',args.candidate)]}
    print(results);save(args.out,results)
