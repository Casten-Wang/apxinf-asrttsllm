"""Constrain A's TTS workspace without replacing its model binaries or gateway."""
import ast,json,hashlib,sys
from pathlib import Path as P
from matched import identity
from trials import write
from resources import summarize
from admission import admit

A='A28'; base=P('runs/fitAm02');actual=P('runs/smokeA')
libpaths=['LLM_BIN','ASR_SO_DIR','TTS_LIB_DIR']
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def load(p):return json.loads(p.read_text())
def verify_tree():
    # Generic loader inherits B's switches. Explicitly restore the two read by
    # Ac, reject any unexpected crossovers in a later version of the launcher.
    b=load(P('runs/fitB03/env.json'));a=load(base/'env.json')
    extra=set(b)-set(a); keys=set()
    for p in P('apps/Ac').rglob('*.py'):
        keys.update(t.value for t in ast.walk(ast.parse(p.read_bytes())) if isinstance(t,ast.Constant) and isinstance(t.value,str))
        orig=P('apps/A')/p.relative_to('apps/Ac')
        if p.name!='qwen3_asr.py':assert sha(p)==sha(orig),p
    assert keys&extra=={'CLAUSE_NEXT_MIN_CHARS','VAD_SPEC_ASR_FRAMES'},keys&extra
    for p in ['gateway/session_orchestrator.py','workers/qwen3_tts_server.py']:
        assert sha(P('apps/Ac',p))+'  '+p in P('reports/evidence/a-archive10.txt').read_text()
    return a,b,extra

def create():
    a,b,extra=verify_tree(); config=load(P('Am.json'))
    config.update({k:v for k,v in a.items() if b.get(k)!=v and k not in {'LLM_PID_FILE','RUN_DIR','QWEN3_ASR_PY_ROOT','QWEN3_ASR_SO_DIR','QWEN3_TTS_LIB_DIR'}})
    config.update({k:'0' for k in extra})
    config.update(CLAUSE_NEXT_MIN_CHARS='18',VAD_SPEC_ASR_FRAMES='2',APXINF_QWEN3TTS_CODEC_BUCKETS='4,16,28',APXINF_QWEN3TTS_CODEC_SHARED_BUCKET='28',APXINF_QWEN3TTS_MAX_WINDOW='3')
    write(A,None,**config)
    print(A,'override only',sorted(k for k,v in config.items() if k in a and v!=a[k]))

def check(label,part):
    a,b,extra=verify_tree(); d=P('runs',label); inv=load(d/'invocation.json');c,manifest=identity(d,A)
    assert (inv['arm'],inv['parts'])==(A,part)
    orig=load(actual/'sha.json');assert set(c)-set(a)==extra
    assert {k for k,v in c.items() if k in a and a[k]!=v}=={'APXINF_QWEN3TTS_CODEC_BUCKETS','APXINF_QWEN3TTS_CODEC_SHARED_BUCKET','APXINF_QWEN3TTS_MAX_WINDOW'}
    for k in libpaths:
        p=c[k]+('' if k=='LLM_BIN' else '/apxinf_py.so');assert manifest[p]==orig[p]
    s=summarize(d);assert s['exit_ok'] and not s['safety_stop'] and s['extra_swap_MiB']<32 and s['peak_C']<84
    assert s['min_available_MiB']>(2400 if part=='all' else 7500)
    log=(d/'tts.log').read_text();assert 'codec graph 28 frames captured' in log
    if part=='all':admit(A,label,['w00_weather','w03_fruits','n02_short_command'])
    else:
        assert inv['commands']==['tts/mandarin.py'] and "reaped ['tts', 'probe']" in P(label+'.log').read_text()
        r=load(d/'results.json');ref=load(P('runs/langA/results.json'))
        assert len(r['rows'])==24 and r['texts']==ref['texts']
        for f in ('tts/mandarin.py','tts/tts_probe.py'):
            assert load(d/'sha.json')[str(P(inv['app']).parents[1]/f)]==sha(P(f))
        assert [v['key'] for v in r['rows']]==list(r['texts'])
        bykey={v['key']:v for v in ref['rows']}
        for v in r['rows']:
            k=v['key'];assert sha(d/'pcm'/(k+'_0.pcm'))==v['sha256']
            assert (v['active_ms']<100)==(bykey[k]['active_ms']<100) and v['clip_fraction']<=.001,k
    print(label,s['min_available_MiB'],s['peak_C'],s['extra_swap_MiB'])
if __name__=='__main__':
    assert __debug__
    if len(sys.argv)==1:create()
    else:check(*sys.argv[1:])
