"""Exercise existing release checks on a disposable patched Cap copy only."""
import asyncio, hashlib, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]

def verify():
    if not __debug__:raise RuntimeError('enable assertions')
    os.chdir(ROOT)
    sys.path[:0]=[str(ROOT),str(ROOT/'dialogue/capability')]
    import test_capability as c
    import check_release
    cfg=json.loads((ROOT/'CapP.json').read_text())
    with tempfile.TemporaryDirectory(dir=HERE) as folder:
        app=Path(folder)/'Cap';cfg['APP_VARIANT']=str(app)
        for name in ('gateway','workers'):shutil.copytree(ROOT/'apps/Cap'/name,app/name)
        p=subprocess.run(['patch','-f','-F','0','-p1','-i',str(HERE/'delivery.patch')],cwd=app,capture_output=True,text=True,check=True)
        assert not any(x in (p.stdout+p.stderr).lower() for x in ('offset','fuzz'))
        print('gateway',hashlib.sha256((app/c.fixture.GW).read_bytes()).hexdigest())
        arm=Path(folder)/'candidate';arm.with_suffix('.json').write_text(json.dumps(cfg))
        # Upstream capability tests require their specific DialogW1 prompt.
        # The release suite below uses CapP, the actual candidate.
        with patch.dict(os.environ,{**c.fixture.ENV,**c.CONFIG,c.FLAG:'1','LLM_PID_FILE':''},clear=True):
            async def run():await asyncio.wait_for(c.exercise(c.load(app)),timeout=35)
            asyncio.run(run())
        check_release.suite(str(arm))

if __name__=='__main__':verify()
