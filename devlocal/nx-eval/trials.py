"""Generate isolated experiment configurations, preserving the input bundles."""
import json,sys
from pathlib import Path as P
R='/home/wwxq/apxopt/results/nx_eval_953de4'
def write(name,base,**extra):
    cfg=json.loads(P(base+'.json').read_text()) if base else {}
    cfg.update({k:str(v) for k,v in extra.items()});value=json.dumps(cfg,indent=2,sort_keys=True)+'\n'
    path=P(name+'.json'); assert not path.exists() or path.read_text()==value,name
    path.write_text(value)
if __name__=='__main__':
    write('As',None,APXINF_MINICPM5_KV_CAPACITY=1536,APXINF_MINICPM5_PREFILL_CAPACITY=256,CUDA_MODULE_LOADING='LAZY')
    write('KU','K',LLM_BIN=R+'/builds/kv/utf8/apxinf-llm-server')
    write('KUP','KU',APXINF_LLM_KV_PROMPT_ONLY=1)
    write('H0','H',LLM_BIN='/home/wwxq/apxopt/libs/llm/apxinf-llm-server-r2f',ASR_NATIVE_TOKENIZER=0)
    write('HK','H',APXINF_LLM_KV_REUSE=1,APXINF_MINICPM5_PREFILL_LIVE_BUCKETS=1,APXINF_LLM_KV_DEBUG=0)
    write('AS1',None,APP_VARIANT='H',ASR_SO_DIR=R+'/builds/asr/lib',APXINF_ASR_PACKED_GEMV='lm_single')
    if len(sys.argv)>1:
        lib=sys.argv[1];assert lib.startswith(R+'/builds/tts/runs/') and lib.endswith('/lib')
        write('TC0',None,APP_VARIANT='H',TTS_LIB_DIR=lib)
        write('TC1','TC0',APXINF_TTS_PACK_FIXED_ROWS=1)
        write('TC2','TC0',APXINF_TTS_BF16_PERSIST_KV4=1)
        write('TC3','TC0',APXINF_TTS_CODEC_READ_SLICE=1)
        for n in (8,16,32):write('TC'+str(n),'TC3',APXINF_TTS_CODEC_TAIL_FRAMES=n)
