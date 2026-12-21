"""Apply the conversation and audio fixes to an immutable J snapshot, with no edits in place."""
from integrate import files, Path, TemporaryDirectory, shutil, subprocess, write

PATCHES = ('tts/extra/boundary.patch','tts/extra/stream.patch','llm/gateway_turn_commit.patch')

def assemble():
    root=Path('apps');dest=root/'M'
    with TemporaryDirectory(dir=root) as d:
        src=Path(d)/'M'
        shutil.copytree(root/'J',src,ignore=shutil.ignore_patterns('__pycache__','*.orig'))
        for patch in PATCHES:
            subprocess.run(['patch','-F','0','-f','-p1'],cwd=src,input=Path(patch).read_bytes(),check=True)
        for p in src.rglob('*.orig'):p.unlink()
        for p in src.rglob('*.py'):compile(p.read_bytes(),str(p),'exec')
        if dest.exists():assert files(dest)==files(src),'preserve previous M'
        else:src.rename(dest)
    for arm,base in [('M','JS'),('M23','JS23')]:
        write(arm,base,APP_VARIANT='M')
        write(arm+'K',arm,APXINF_LLM_KV_REUSE=1,APXINF_MINICPM5_PREFILL_LIVE_BUCKETS=1,APXINF_LLM_KV_DEBUG=0)
    print(files(dest)['gateway/session_orchestrator.py'])
if __name__=='__main__':assemble()
