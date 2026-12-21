from trials import write,R
write('AS0',None,APP_VARIANT='H',ASR_SO_DIR=R+'/builds/asr/lib')
write('ASn',None,APP_VARIANT='H',ASR_NATIVE_TOKENIZER=1)
write('ASp','AS1',ASR_NATIVE_TOKENIZER=1)
write('U0','KU',APXINF_LLM_KV_REUSE=0)
