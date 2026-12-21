"""Rebuild the opt-in completion protocol on top of the M snapshot."""
from integrate import files, Path, TemporaryDirectory, shutil, subprocess, write

def assemble(name, parent, patches):
    root=Path('apps');dest=root/name
    with TemporaryDirectory(dir=root) as d:
        src=Path(d)/name
        shutil.copytree(root/parent,src,ignore=shutil.ignore_patterns('__pycache__','*.orig'))
        for patch in patches:
            subprocess.run(['patch','-F','0','-f','-p1'],cwd=src,input=Path(patch).read_bytes(),check=True)
        for p in src.rglob('*.orig'):p.unlink()
        for p in src.rglob('*.py'):compile(p.read_bytes(),str(p),'exec')
        if dest.exists():assert files(dest)==files(src),'preserve previous '+name
        else:src.rename(dest)
    print(name,files(dest)['gateway/session_orchestrator.py'])
if __name__=='__main__':
    assemble('N','M',['tts/extra/completion.patch'])
    for base in ('M','M23'):
        write('N'+base[1:],base,APP_VARIANT='N',TTS_COMPLETION_V1=1,APXINF_LLM_KV_REUSE=0,APXINF_MINICPM5_PREFILL_LIVE_BUCKETS=1)
