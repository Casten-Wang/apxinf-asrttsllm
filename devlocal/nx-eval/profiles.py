import json
from pathlib import Path as P
R='/home/wwxq/apxopt/results/nx_eval_953de4'
def profile(name,cfg):P(name+'.json').write_text(json.dumps({k:str(v) for k,v in cfg.items()},indent=2)+'\n')
kv=dict(LLM_BIN=R+'/builds/kv/original/apxinf-llm-server',APXINF_LLM_KV_REUSE=1,APXINF_MINICPM5_PREFILL_LIVE_BUCKETS=1)
profile('K',dict(kv,APP_VARIANT='B',APXINF_LLM_KV_DEBUG=1))
profile('KP',dict(kv,APP_VARIANT='B',APXINF_LLM_KV_DEBUG=1,APXINF_LLM_KV_PROMPT_ONLY=1))
def codec(first,window,bucket):
 assert bucket>=window+25
 return dict(APXINF_QWEN3TTS_STREAM_FRAMES=first,APXINF_QWEN3TTS_MAX_WINDOW=window,APXINF_QWEN3TTS_CODEC_BUCKETS=f'4,16,{bucket}',APXINF_QWEN3TTS_CODEC_SHARED_BUCKET=bucket)
fast=dict(APXINF_TTS_I8_GRID=32,APXINF_TTS_BF16_GRID=8,QWEN3_TTS_REUSE_PCM=1)
for f,w,b in [(1,3,28),(2,3,28),(1,4,32),(2,6,32),(1,7,32),(2,8,36)]:
 profile('T'+str(f)+str(w),dict(fast,APP_VARIANT='C',**codec(f,w,b)))
