"""Isolated pause experiment. Use original client and ASR, never deploy."""
import ast,os,re,sys,json,shutil,types
from pathlib import Path as P
from unittest.mock import patch
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from final47 import ablate as ab
from matched import identity,summarize,validate_rows
from paced14.run import verify
src=P('apps/Edge28');app=P('apps/Pause49');cfg=P('P49.json');gateway='gateway/session_orchestrator.py';flag='VAD_WAIT_FRAGMENT'
ab.ARMS['P49']=(app.name,flag,'',P(gateway).name)
cat={r['id']:r for r in json.loads(P('catalog.json').read_bytes())}
ids=[k for k in cat if k.startswith(('gap_','drop_'))]+['n04_q_pause350','n05_s_pause600','n06_open_pause1000','n07_open_trailing','p04_long_pause600','w00_weather','w03_fruits','n02_short_command','noise_white_s00_w_10s','w_10s']
assert len(set(ids))==len(ids)==22 and set(ids)<=cat.keys()
fragment=r'''        if os.getenv("VAD_WAIT_FRAGMENT") == "1":
            # A request ending at a numeral + classifier may still lack its object.
            # A repeated final syllable in a short time expression may be a stutter.
            if re.fullmatch(
                r"(?:请|帮我|麻烦你?|给我|能不能|可以帮我)?(?:再)?"
                r"(?:推荐|介绍|列举|举出|说出|找出|列出|给出|分享|提供)"
                r"(?:一下)?[一二两三四五六七八九十百几0-9]{1,3}[个件种条本位项款首部道家份张篇台套座点类]",
                core,
            ) or re.fullmatch(r"(?:[昨今明前后]天天|[去今明前后]年年|[上这下]周周)", core):
                return "open", self._text_ep_open_frames
'''
def source():
    text=(src/gateway).read_text();mark='        # Explicit open punctuation at the tail'
    assert text.count(mark)==1
    return text.replace(mark,fragment+mark)
def decision(text):
    tree=ast.parse(text);f,=[k for k in ast.walk(tree) if isinstance(k,ast.FunctionDef) and k.name=='_text_endpoint_decision'];f.returns=None
    ns={'os':os,'re':re};exec(compile(ast.Module(body=[f],type_ignores=[]),'decision','exec'),ns)
    obj=types.SimpleNamespace(**{'_text_ep_'+k+'_frames':v for k,v in dict(question=12,neutral=46,request=40,open=80).items()})
    return lambda s:ns[f.name](obj,s)
def test():
    h=decision(source());b=decision((src/gateway).read_text())
    pos=['请推荐三种。','请列出两个','介绍一下三本。','明天天。','今年年','给我分享5首','说出四位','这周周']
    neg=['请推荐三种颜色。','请给我三种。','请推荐三个？','推荐三种吧','我选三个','来三份','列出三个例子','明天','天天','天气怎么样？','今天是星期三','今年年底','去年年初','请把灯关掉','一共三件','请停止','算了','请推荐两本书！','请你开灯','好','',None]
    sets={}
    for label in ['cycle32-turns','cycle32-common','warm14B-hard','wide41B-extra','warm18B-controls','noise26-hard','warm17C-turns']:
        sets[label]=ab.rows(P('runs',label))
    samples={t for r in cat.values() for t in (r.get('ref'),) if t}|{t for rows in sets.values() for r in rows for t in r['asr']}
    with patch.dict(os.environ,{flag:'0','VAD_COMPLETE_COMMAND':'1'}):
        for t in [*samples,*pos,*neg]:assert b(t)==h(t)
        os.environ[flag]='1'
        for t in pos:assert h(t)==('open',80) and h(t)!=b(t),t
        for t in neg:assert h(t)==b(t),t
        changed={t for t in samples if h(t)!=b(t)};print('unique',len(samples),'affected',sorted(changed))
        for label,rows in sets.items():
            affected=[(r['id'],t) for r in rows for t in r['asr'] if t in changed]
            print(label,len(rows),affected)
            # Loss can leave an actual final fragment. Count its extra wait in the trial.
            for r in rows:
                if any(t in changed for t in r['asr']):
                    assert r['id'] in ids
                    if len(r['asr'])==1:
                        assert r['id'].startswith('drop_') and r['ref']!=r['asr'][0]
                        print('risk: delayed final fragment',r['id'])
        assert not any(r.get('ref') in changed for r in cat.values())
    compile(source(),str(app/gateway),'exec')
def prepare():
    assert not app.exists() and not cfg.exists();identity(P('runs/fitF32'),'F32')
    shutil.copytree(src,app,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    (app/gateway).write_text(source());cfg.write_text(json.dumps(dict(json.loads(P('F32.json').read_bytes()),APP_VARIANT=app.name,**{flag:'1'}),indent=2,sort_keys=True)+'\n')
def execute(mode):
    assert (app/gateway).read_text()==source()
    assert [p.relative_to(app).as_posix() for p in app.rglob('*') if p.is_file() and ab.digest(p)!=ab.digest(src/p.relative_to(app))]==[gateway]
    assert json.loads(cfg.read_bytes())==dict(json.loads(P('F32.json').read_bytes()),APP_VARIANT=app.name,**{flag:'1'})
    labels=['fitP49','pause49F','pause49P'];call=ab.call
    if mode=='run':
        assert all(not P(k+'.log').exists() and not P('runs',k).exists() for k in labels)
        call('ssh','nx','cd '+ab.ROOT+' && '+' && '.join('test ! -e '+str(i) for i in [app,cfg]+['runs/'+l for l in labels])+' && df -h .')
        call('./nx.sh','put',str(cfg),str(app))
        paths=[cfg,*app.rglob('*.py'),app/'web/index.html',*map(P,'F32.json B.env guard.py voice.py catalog.json paced14/voice.py meeting10/meeting_probe.py'.split())]
        call('ssh','nx','cd '+ab.ROOT+' && sha256sum --quiet -c -',input=''.join(f'{ab.digest(p)}  {p}\n' for p in paths).encode())
        call('./bench.sh','P49',labels[0],'all',ab.SMOKE)
    ab.check('P49');cmd='paced14/voice.py '+' '.join(ids)
    for arm,label in zip(('F32','P49'),labels[1:]):
        root=P('runs',label)
        if mode=='run' and not root.exists():call('./bench.sh',arm,label,'all',cmd)
        assert identity(root,arm)==identity(P('runs','fit'+arm),arm)
        s=summarize(root);assert s['exit_ok'] and not s['safety_stop'] and s['min_available_MiB']>2400 and s['peak_C']<84 and s['extra_swap_MiB']<32,s
        assert "reaped ['llm', 'tts', 'asr', 'gw', 'probe']" in P(label+'.log').read_text()
        assert json.loads((root/'invocation.json').read_bytes())['commands']==[cmd]
        rows=ab.rows(root);starts=list(map(json.loads,(root/'starts.jsonl').read_bytes().splitlines()))
        assert len(ids)==len(starts)==validate_rows(cmd.replace('paced14/',''),rows,cat)
        for x,y in zip(rows,starts):assert all(x[k]==y[k] for k in ['id','tag','eos']) and 10000<y['temp_mC']<=75800 and y['avail_kib']>2400*1024
        print(arm,s['min_available_MiB'],s['peak_C'],[(r['id'],r['asr']) for r in rows if len(r['asr'])!=1])
if __name__=='__main__':
    assert __debug__;test();mode=sys.argv[1]
    if mode=='prepare':prepare()
    if mode in ('run','verify'):execute(mode)
