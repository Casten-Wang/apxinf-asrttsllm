"""Controlled toggles. Do not rewrite earlier experimental settings."""
import json
from pathlib import Path
from trials import write

def usecodec(k):
    return {key:v for key,v in json.loads(Path(k+'.json').read_text()).items() if key.startswith('APXINF_QWEN3TTS_')}
if __name__=='__main__':
    write('JS','J',LLM_RESUME_AUDIO_MS=0)
    write('JS23','JS',**usecodec('T23'))
    write('DS','D',LLM_RESUME_AUDIO_MS=0)
    write('DS23','DS',**usecodec('T23'))
