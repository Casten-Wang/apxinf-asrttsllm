"""Port only the previously tested quiet-prefix cut to F32 and check either archive."""
import difflib, json, hashlib, shutil,sys,subprocess
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
import matched, assess
from integration32.startup import load
base=P('apps/Edge28');dest=P('apps/Quiet37');config=P('F37.json')
ids='w00_weather w03_fruits n02_short_command n03_math_question w01_greet w_30s'.split()

def port():
    files={}
    for f in base.rglob('*'):
        if not f.is_file() or '__pycache__' in f.parts:continue
        rel=f.relative_to(base);data=f.read_bytes()
        if rel.name in ('session_orchestrator.py','qwen3_tts_server.py'):
            before=P('apps/Interrupt',rel).read_text().splitlines(True)
            after=P('apps/Quiet17',rel).read_text().splitlines(True)
            text=data.decode(); edits=0
            for op,i,j,x,y in difflib.SequenceMatcher(None,before,after,autojunk=False).get_opcodes():
                if op=='equal':continue
                assert op=='insert' and i==j
                context=''.join(before[i-3:i+1]);assert text.count(context)==1, context
                text=text.replace(context,''.join(before[i-3:i]+after[x:y]+before[i:i+1]));edits+=1
            assert edits==(1 if rel.name.startswith('session') else 2)
            compile(text,str(rel),'exec');data=text.encode()
        files[dest/rel]=data
    cfg=dict(load(P('F32.json')),APP_VARIANT=dest.name,TTS_QUIET400='1')
    files[config]=(json.dumps(cfg,sort_keys=True,indent=2)+'\n').encode()
    return files

def build():
    files=port()
    for f,data in files.items():
        if not f.exists():
            f.parent.mkdir(parents=True,exist_ok=True)
            with f.open('xb') as fp:fp.write(data)
        assert f.read_bytes()==data
    suite=P('tts/quiet17/check.py').read_text().replace('apps/Quiet17',str(dest)).replace('Q17.json',str(config))
    subprocess.run([sys.executable,'-B','-W','error','-c',suite],check=True)

def verify(arm):
    root=P('runs','fit'+arm);cmd='voice.py '+' '.join(ids)
    assert load(root/'invocation.json')['commands']==[cmd]
    matched.admit(arm,root.name,ids);env,files=matched.identity(root,arm)
    cat={r['id']:r for r in load(P('catalog.json'))};rows=list(map(json.loads,(root/'voice.jsonl').read_text().splitlines()))
    assert matched.validate_rows(cmd,rows,cat)==6
    assert (env.get('TTS_QUIET400')=='1')==(arm=='F37')
    if arm=='F37':
        for f,data in port().items():assert f.read_bytes()==data
        cfg,orig=matched.identity(P('runs/fitF32'),'F32')
        assert {k for k in cfg.keys()|env.keys() if cfg.get(k)!=env.get(k)}=={'TTS_QUIET400','APP_VARIANT','QWEN3_ASR_PY_ROOT'}
        def common(g):return {k.replace('/Edge28/','/Quiet37/'):v for k,v in g.items() if P(k).name not in ('session_orchestrator.py','qwen3_tts_server.py','F32.json','F37.json')}
        assert common(orig)==common(files)
    scores=assess.read_run(arm,root,cat,load(P('runs/semProbe/tails.json')))
    assert len(scores)==6
    for r,m in zip(rows,scores):
        c=[e for _,e in r['events'] if e['type']=='tts_clause'];assert r['id']==m['id']
        print(arm,r['id'],m['speech_to_sustained_ms'],m['web_max_stall_ms'],[(z['attempts'],z['failed'],z['tail_cut']) for z in c]);
        if arm=='F32':assert c and not any(z['failed'] or z['tail_cut'] for z in c)
    return rows,scores
if __name__=='__main__':
    assert __debug__
    if sys.argv[1:]==['build']:build();verify('F32')
    else:
        a,m=verify('F32');b,n=verify('F37')
        for r,s in zip(a,b):
            wav=lambda label,row:hashlib.sha256(P('runs',label,row['tag']+'.wav').read_bytes()).hexdigest()
            print(r['id'],r['asr']==s['asr'],r['reply']==s['reply'],wav('fitF32',r)==wav('fitF37',s))
