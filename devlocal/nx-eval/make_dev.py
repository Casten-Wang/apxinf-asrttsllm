import subprocess as sp,shutil,json
from profiles import R,profile,P,fast,codec
p=P('apps/D');shutil.copytree('apps/C',p,dirs_exist_ok=True)
for name in ['gateway_stop','worker_stop']:
 sp.run(['patch','-p1','-F','0','-f','-d',str(p)],stdin=open('tts/extra/'+name+'.patch'),check=True)
cfg=json.loads(P('C.json').read_text());cfg.update(fast,APP_VARIANT='D',TTS_STOP_SILENCE=1,LLM_RESUME_AUDIO_MS=320,TTS_STREAM_QUIET=1,TTS_INNER_PAUSE=1,GW_HISTORY_TURNS=16)
profile('D',cfg)
profile('Du',dict(cfg,LLM_BIN=R+'/builds/kv/utf8/apxinf-llm-server',GW_VOICE_BRIEF=1,ASR_NATIVE_TOKENIZER=1))
