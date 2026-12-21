from pathlib import Path as P
import shutil,json
if not P('apps/Ac').exists():shutil.copytree('apps/A','apps/Ac')
a='python/apxinf/policies/impls/qwen3_asr.py'
for src,tgt in [('A','Ac'),('B','C')]:
 s=(P('apps')/src/a).read_text();assert 'def _load_tokenizer(tokenizer_dir: Path):' in s
 s=s.replace('def _load_tokenizer(tokenizer_dir: Path):','''def _load_tokenizer(tokenizer_dir: Path):
    import os
    if os.environ.get("ASR_NATIVE_TOKENIZER") == "1":
        from tokenizers import Tokenizer
        return Tokenizer.from_file(str(tokenizer_dir / "tokenizer.json"))''');(P('apps')/tgt/a).write_text(s)
cfg=dict(ASR_NATIVE_TOKENIZER='1',APXINF_MINICPM5_KV_CAPACITY='1536',APXINF_MINICPM5_PREFILL_CAPACITY='256',APXINF_QWEN3TTS_CODEC_BUCKETS='4,16,42',APXINF_QWEN3TTS_CODEC_SHARED_BUCKET='42',CUDA_MODULE_LOADING='LAZY')
P('Ac.json').write_text(json.dumps(cfg,indent=2))
