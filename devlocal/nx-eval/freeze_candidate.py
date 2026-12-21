"""Package only a measured, admitted B derivative. No writes to NX or to snapshots."""
import argparse, difflib, hashlib, json, re, subprocess, tempfile
from pathlib import Path as P
from matched import admit, identity

NEED = ['w00_weather','w03_fruits','n02_short_command']
BUILD = ['build.py','llm/build.sh','llm/kv.patch','llm/rebuild.sh','llm/stream_utf8.patch']

def digest(data):return hashlib.sha256(data).hexdigest()
def read(p):return json.loads(P(p).read_bytes())
def dump(data):return (json.dumps(data,sort_keys=True,ensure_ascii=False,indent=2)+'\n').encode()

def snapshot(name,arm):
    admit(arm,name,NEED)
    path=P('runs',name);inv=read(path/'invocation.json');app=P(inv['app'])
    cfg,sha=identity(path,arm)
    files={str(P(k).relative_to(app)):v for k,v in sha.items() if k.startswith(str(app)+'/')}
    local=P('apps',app.name)
    tree={str(p.relative_to(local)):p.read_bytes() for p in local.rglob('*') if p.is_file() and p.name!='README.md' and '__pycache__' not in p.parts}
    assert files=={k:digest(v) for k,v in tree.items()}
    native=[cfg['LLM_BIN'],cfg['ASR_SO_DIR']+'/apxinf_py.so',cfg['TTS_LIB_DIR']+'/apxinf_py.so']
    return tree,dict(config=cfg,app_sha256=files,arm=arm,admission=name,binaries={key:sha[key] for key in native},root=str(app.parents[1]),app=str(app))

def patch(old,new):
    if new.keys()!=old.keys():raise ValueError('review file set')
    changed=sorted(k for k in old if new[k]!=old[k]);parts=[]
    for k in changed:
        if not (new[k].endswith(b'\n') and old[k].endswith(b'\n')):raise ValueError('review line endings '+k)
        parts.extend(difflib.unified_diff(old[k].decode().splitlines(True),new[k].decode().splitlines(True),'a/'+k,'b/'+k))
    data=''.join(parts).encode()
    with tempfile.TemporaryDirectory() as tmp:
        for k in changed:
            src=P(tmp,k);src.parent.mkdir(exist_ok=True,parents=True);src.write_bytes(old[k])
        subprocess.run(['patch','-p1','-F','0','-f'],input=data,cwd=tmp,check=True)
        for k in changed:assert P(tmp,k).read_bytes()==new[k]
    return changed,data

def package(arm,fit,out):
    if not __debug__ or not all(re.fullmatch('[a-zA-Z0-9_-]+',s) for s in (arm,fit)):raise ValueError('bad parameter')
    if out.exists():raise FileExistsError(out)
    old,b=snapshot('fitB03','B');new,c=snapshot(fit,arm)
    assert b['root']==c['root'] and c['config']['APXINF_LLM_KV_PROMPT_ONLY']=='1'
    cfg=read(arm+'.json');assert all(c['config'][k]==v for k,v in cfg.items())
    assert c['app']==c['root']+'/apps/'+cfg['APP_VARIANT']
    changed,diff=patch(old,new)
    files={'from_B.patch':diff,arm+'.json':P(arm+'.json').read_bytes(),'B.env':P('B.env').read_bytes()}
    files.update({'app/'+k:v for k,v in new.items()})
    build=read('runs/buildU/sha.json')
    for k in BUILD:
        files[k]=P(k).read_bytes();assert digest(files[k])==build[c['root']+'/'+k]
    assert all('[EXIT] exit_code=0 ' in P(n+'.log').read_text() for n in ['buildKV','buildU'])
    llm=c['config']['LLM_BIN'];assert c['binaries'][llm]+'  '+llm in P('buildU.log').read_text()
    assert len(set(c['binaries'].items())&set(b['binaries'].items()))==2
    files['weights.json']=P('runs/modelIDs/weights.json').read_bytes();weights=read('runs/modelIDs/weights.json')
    assert all(w['path']==c['config'][w['kind']] or w['path'].startswith(c['config'][w['kind']]+'/') for w in weights)
    js=json.loads(subprocess.check_output(['node','client/test_stream.cjs']));assert js['sha256']['patched']==digest(new['web/index.html'])
    files['client-check.json']=dump(js)
    delta={k:[b['config'].get(k),c['config'].get(k)] for k in set(b['config'])|set(c['config']) if b['config'].get(k)!=c['config'].get(k)}
    files['manifest.json']=dump(dict(candidate=c,baseline=b,changes=changed,environment_delta=delta,
        omitted_dynamic=['RUN_DIR','LLM_PID_FILE'],weights_source='runs/modelIDs/weights.json',
        scope='NX isolated evaluation only. No native libraries or weights included. Smoke admission only.'))
    files['SHA256SUMS']=''.join(digest(v)+'  '+k+'\n' for k,v in sorted(files.items())).encode()
    out.mkdir(parents=True)
    for k,v in files.items():
        target=out/k;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(v)
    subprocess.run(['shasum','-a','256','-c','SHA256SUMS'],cwd=out,stdout=subprocess.DEVNULL,check=True)
    print(arm,len(new),'app files, patched',changed,len(delta),'changed settings,',js['passed'],'client tests, manifest sha256',digest(files['manifest.json']))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('arm');p.add_argument('fit');p.add_argument('out',type=P);package(**vars(p.parse_args()))
