"""Run the isolated dialogue combination. No invocation starts board work by default."""
import sys,json,subprocess,hashlib,shlex
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from final47.ablate import SMOKE,ROOT,rows,call,digest
from matched import identity,admit,validate_rows,summarize
from paced14.run import verify
from meeting10.run import ensure
from final50.dialog import TARGETS,target_text

ARM='J54'; APP=P('apps/Joint54'); CFG=P('J54.json'); FIT='fitJ54'; PREFIX='joint54'; TURN=PREFIX+'-turns'; RB='rbJoint54'; SPEC=':'.join([ARM,PREFIX,FIT]); RUN=P('runs')
flags=dict(APP_VARIANT=APP.name,GW_UPDATED_STEPS='1',CLAUSE_QUOTE_FIRST='1',TTS_HINT42='1')

def required():
    cfg,h=identity(RUN/'fitF32','F32');assert json.loads(CFG.read_bytes())==dict(json.loads(P('F32.json').read_bytes()),**flags)
    for f in APP.rglob('*.py'):compile(f.read_bytes(),str(f),'exec')
    for name in ['gateway/user_steps.py','gateway/hint42.py','gateway/clause_splitter.py','gateway/session_orchestrator.py']:assert (APP/name).is_file()
    files={k:v for k,v in h.items() if '/apps/' not in k}
    for f in [CFG,*APP.rglob('*.py'),APP/'web/index.html',*map(P,['paced14/voice.py','meeting10/meeting_probe.py','readback/readback.py'])]:files[ROOT+'/'+str(f)]=digest(f)
    return files

def remote(paths,unused):
    checks=['cd '+shlex.quote(ROOT),*['test ! -e '+shlex.quote(str(s)) for s in unused]]
    if paths:checks.append('sha256sum --quiet -c -')
    call('ssh','nx',' && '.join(checks),input=''.join(f'{v}  {k}\n' for k,v in paths.items()).encode())

def free_labels(names):
    for k in names:assert not (RUN/k).exists() and not P(k+'.log').exists(),k
    return [RUN/k for k in names]

def smoke():
    d=RUN/FIT;admit(ARM,FIT,SMOKE.split()[1:]);curr,h=identity(d,ARM);cfg,_=identity(RUN/'fitF32','F32')
    assert curr==dict({k:v.replace('/Edge28/','/Joint54/') for k,v in cfg.items()},**flags)
    need=required();assert h.items()<=need.items() and len(h)==67
    assert json.loads((d/'invocation.json').read_bytes())['commands']==[SMOKE]
    assert validate_rows(SMOKE,rows(d),{r['id']:r for r in json.loads(P('catalog.json').read_bytes())})==6
    for a,b in zip(rows(d),rows(RUN/'fitF32')):
        assert all(a[k]==b[k] for k in ['id','sha256','asr','reply'])
        assert digest(d/(a['tag']+'.wav'))==digest(RUN/'fitF32'/(b['tag']+'.wav'))
        clauses=[e for _,e in a['events'] if e['type']=='tts_clause'];assert clauses and not any(e['failed'] or e['tail_cut'] for e in clauses)
    assert '[gw-update]' not in (d/'gw.log').read_text()

def check_turns():
    smoke();assert (RUN/TURN/'voice.jsonl').is_file();verify(ARM,PREFIX,FIT,'turns',False)
    for x,y in zip(rows(RUN/TURN),rows(RUN/'cycle32-turns')):
        assert (x['id'],x['sha256'],x['eos'])==(y['id'],y['sha256'],y['eos'])
        if x['id'] in TARGETS or x['asr']!=y['asr'] or x['reply']!=y['reply']:
            print(x['id'],x['asr'],x['reply'],target_text(x['id'],x['reply']) if x['id'] in TARGETS else 'review')

def main(mode):
    assert __debug__ and mode in ['plan','start','smoke','dialog','verify','expand','read']
    h=required();print(SMOKE,len(h))
    if mode=='plan':return
    if mode=='start':
        remote({},[CFG,APP,*free_labels([FIT,TURN,RB])]);call('./nx.sh','put',str(CFG),str(APP));remote(h,[RUN/FIT]);call('./bench.sh',ARM,FIT,'all',SMOKE)
    smoke()
    if mode=='smoke':return
    if mode in ('dialog','start'):
        remote(h,free_labels([TURN,RB]));verify(ARM,PREFIX,FIT,'turns',True);check_turns();call('./validation.sh','rb',RB,TURN);return
    check_turns()
    if mode=='verify':return
    if mode=='expand':
        parts=['common','hard','controls','barge','recovery','wire'];remote(h,free_labels([PREFIX+'-'+k for k in parts]+['meeting54J','rbJ54Core']))
        for scene in ['common','hard','controls','barge']:verify(ARM,PREFIX,FIT,scene,True)
        call('python3','-B','-u','matched.py','--arm',SPEC,'recovery','wire','--execute');ensure(ARM,FIT,'meeting54J',True)
    if mode in ('read','expand'):
        names=[PREFIX+'-'+k for k in ('common','hard','controls')];remote(h,free_labels(['rbJ54Core']))
        for scene in ('common','hard','controls'):
            assert (RUN/(PREFIX+'-'+scene)/'voice.jsonl').is_file();verify(ARM,PREFIX,FIT,scene,False)
        call('./validation.sh','rb','rbJ54Core',*names)
if __name__=='__main__':main(sys.argv[1] if len(sys.argv)==2 else 'plan')
