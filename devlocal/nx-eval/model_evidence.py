"""Stream hashes with a bounded buffer inside the existing board lock, without model startup."""
import os,hashlib,json
from pathlib import Path
items=[]
for var in ('ASR_MODEL_DIR','ASR_TOKENIZER_DIR','LLM_MODEL_DIR','TTS_MODEL_DIR','TTS_VOICEPACK','SMART_TURN_ONNX'):
    root=Path(os.environ[var]);sources=sorted(root.rglob('*')) if root.is_dir() else [root]
    for p in sources:
        if not p.is_file() or any(seg in ('.git','.cache') for seg in p.parts):continue
        before=p.stat();digest=hashlib.sha256()
        with p.open('rb') as f:
            for block in iter(lambda:f.read(1024*1024),b''):digest.update(block)
        assert before.st_mtime_ns==p.stat().st_mtime_ns
        items.append(dict(kind=var,path=str(p),bytes=before.st_size,mtime_ns=before.st_mtime_ns,sha256=digest.hexdigest()))
    print(var,len(items),flush=True)
with (Path(os.environ['RUN_DIR'])/'weights.json').open('x') as out:json.dump(items,out,indent=2)
