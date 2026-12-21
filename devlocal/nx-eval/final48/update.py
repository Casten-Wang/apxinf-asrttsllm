"""Build a request-only gateway variant, run identical six checks then two conversations."""
import sys,json,hashlib,shutil,subprocess,ast,copy
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from final47.ablate import SMOKE,ROOT,rows,call,digest
from llm.update42 import steps
from matched import admit,identity,validate_rows
from paced14.run import verify
src=P('apps/Edge28');app=P('apps/Update48');cfg=P('U48.json');gateway='gateway/session_orchestrator.py';addon='gateway/user_steps.py'

def desired():
    text=(src/gateway).read_text()
    hook='''from turn_detector import TurnDetector
from user_steps import render as render_steps


def _request_view(messages):
    if os.getenv("GW_UPDATED_STEPS") != "1":
        return messages
    request = render_steps(messages)
    if request[-1:] != messages[-1:]:
        print("[gw-update] current user step note, messages=%d" % len(request), flush=True)
    return request'''
    text=text.replace('from turn_detector import TurnDetector',hook)
    for name in ['spec.shadow_history','pending_history']:
        marker=f'"messages": {name},';assert text.count(marker)==1
        text=text.replace(marker,f'"messages": _request_view({name}),')
    return text

def prepare():
    assert not cfg.exists() and not app.exists()
    shutil.copytree(src,app,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    shutil.copyfile('llm/update42/steps.py',app/addon);(app/gateway).write_text(desired())
    cfg.write_text(json.dumps(dict(json.loads(P('F32.json').read_bytes()),APP_VARIANT='Update48',GW_UPDATED_STEPS='1'),indent=2,sort_keys=True)+'\n')

def test():
    import os
    assert json.loads(cfg.read_bytes())==dict(json.loads(P('F32.json').read_bytes()),APP_VARIANT='Update48',GW_UPDATED_STEPS='1')
    assert (app/gateway).read_text()==desired() and digest(app/addon)==digest(P('llm/update42/steps.py'))
    def compare(d):return {p.relative_to(d).as_posix():digest(p) for p in d.rglob('*') if p.is_file() and p.suffix!='.pyc' and p.relative_to(d).as_posix() not in (gateway,addon)}
    assert compare(app)==compare(src)
    for p in app.rglob('*.py'):compile(p.read_bytes(),str(p),'exec')
    tree=ast.parse(desired());hook,=[f for f in tree.body if isinstance(f,ast.FunctionDef) and f.name=='_request_view']
    ns={'os':os,'render_steps':steps.render};exec(compile(ast.Module([hook],type_ignores=[]),'view','exec'),ns)
    raw=[];enabled=[]
    from unittest.mock import patch
    for row in rows(P('runs/cycle32-turns')):
        if row['id'].endswith('_t01'):raw=[dict(role='system',content=steps.DEFAULT)]
        raw.append(dict(role='user',content=row['asr'][0]));frozen=copy.deepcopy(raw)
        for flag in ['0','1']:
            with patch.dict(os.environ,GW_UPDATED_STEPS=flag):request=ns['_request_view'](raw)
            assert raw==frozen and request==(steps.render(raw) if flag=='1' else raw)
            if flag=='1' and request[-1]!=raw[-1]:enabled.append(row['id'])
        raw.append(dict(role='assistant',content=row['reply']))
    assert enabled==['s2_t13','s2_t14'],enabled
    print('replay',enabled)

def smoke():
    d=P('runs/fitU48');b=P('runs/fitF32');admit('U48',d.name,SMOKE.split()[1:]);cfg1,files=identity(d,'U48');cfg2,orig=identity(b,'F32')
    def normal(s):return s.replace('/Update48/','/Edge28/')
    assert cfg1['GW_UPDATED_STEPS']=='1' and cfg1['APP_VARIANT']=='Update48'
    assert {k:normal(v) for k,v in cfg1.items() if k not in ('APP_VARIANT','GW_UPDATED_STEPS')}=={k:v for k,v in cfg2.items() if k!='APP_VARIANT'}
    def same(h):return {normal(k):v for k,v in h.items() if not k.endswith((gateway,addon,'F32.json','U48.json'))}
    assert same(files)==same(orig) and any(k.endswith(addon) for k in files)
    assert json.loads((d/'invocation.json').read_bytes())['commands']==[SMOKE]
    assert validate_rows(SMOKE,rows(d),{r['id']:r for r in json.loads(P('catalog.json').read_bytes())})==6
    for r,q in zip(rows(d),rows(b)):
        assert all(r[k]==q[k] for k in ('id','sha256','asr','reply')) and digest(d/(r['tag']+'.wav'))==digest(b/(q['tag']+'.wav'))
    assert '[gw-update]' not in (d/'gw.log').read_text()

def run():
    labels=['fitU48','update48-turns','rbUpdate48'];assert all(not P(l+'.log').exists() and not P('runs',l).exists() for l in labels)
    call('ssh','nx','cd '+ROOT+' && '+' && '.join('test ! -e '+str(i) for i in [app,cfg]+['runs/'+l for l in labels])+' && df -h .')
    call('./nx.sh','put',str(cfg),str(app))
    paths=[cfg,*app.rglob('*.py'),app/'web/index.html',*map(P,'F32.json B.env guard.py voice.py catalog.json paced14/voice.py meeting10/meeting_probe.py readback/readback.py'.split())]
    call('ssh','nx','cd '+ROOT+' && sha256sum --quiet -c -',input=''.join(f'{digest(p)}  {p}\n' for p in paths).encode())
    call('./bench.sh','U48',labels[0],'all',SMOKE);smoke()
    verify('U48','update48',labels[0],'turns',True);call('./validation.sh','rb',labels[2],labels[1])
if __name__=='__main__':
    assert __debug__;mode=sys.argv[1]
    if mode=='prepare':prepare()
    test()
    if mode=='run':run()
    if mode=='verify':smoke();verify('U48','update48','fitU48','turns',False)
