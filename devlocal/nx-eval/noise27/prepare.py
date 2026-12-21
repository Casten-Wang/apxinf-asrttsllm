"""Freeze two lengths for each of the 13 non-speech classes."""
from pathlib import Path
import sys,json,hashlib,itertools
sys.path.insert(0,'asr/noise22')
from varied_extra import extra,negatives
sys.path.insert(0,".")
from asr.endpoint22.endpoint_audit import read_pcm

def freeze():
    index=json.loads(Path('inputs15/index.json').read_text())
    entry=next(s for s in json.loads(Path('catalog.json').read_text()) if s['id']=='n02_short_command')
    sentinel=read_pcm(entry,index[entry['id']]).tobytes()
    check=Path('noise27/sentinel.pcm')
    if not check.exists():
        with check.open('xb') as f:f.write(sentinel)
    assert check.read_bytes()==sentinel
    manifest=[]
    for tag,k,x in itertools.chain(negatives(),extra()):
        if k not in (0,1):continue
        data=x.tobytes(); name=tag+str(k); path=Path('noise27',name+'.pcm')
        if not path.exists():
            with path.open('xb') as f:f.write(data)
        assert data==path.read_bytes()
        manifest.append(dict(name=name,sha=hashlib.sha256(data).hexdigest()))
    assert len(manifest)==26
    out=Path('noise27/inputs.json')
    if not out.exists():
        with out.open('x') as f:json.dump(manifest,f,indent=2)
    assert manifest==json.loads(out.read_text())
if __name__=='__main__':freeze()
