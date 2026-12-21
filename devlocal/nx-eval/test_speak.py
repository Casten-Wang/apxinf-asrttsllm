import os,json,sys,re,ast
from types import SimpleNamespace
from pathlib import Path
from typing import List,Tuple
from unittest.mock import patch
arm=sys.argv[1]; cfg=json.loads(Path(arm+'.json').read_text())
src=Path('apps',cfg['APP_VARIANT'],'gateway/session_orchestrator.py').read_text()
cls=next(n for n in ast.parse(src).body if getattr(n,'name',None)=='VoiceSession')
cls.body=[n for n in cls.body if getattr(n,'name',None) in ['_tts_robust_clean_text','_tts_robust_candidates','_text_endpoint_decision']]
exec(compile(ast.Module(body=[cls],type_ignores=[]),'gateway','exec'))
s=VoiceSession(); s._tts_clause_base=str;s._tts_clause_candidates=lambda t:[t];s._text_ep_request_frames=40;s._text_ep_open_frames=80;s._text_ep_neutral_frames=46;s._text_ep_question_frames=12
with patch.dict(os.environ,cfg,clear=True):
 for text in ['苹果和梨。这些水果富含维生素和水分，','的主意！如果天气晴朗。','小明。记得你住在北京，','需要1.25元！不要付款。','能帮我吗？现在不用了。']:
    rows=s._tts_robust_candidates(text);assert len(rows)>=4 and len(rows)==len(set(rows))
    for row in rows:
        assert re.sub(r'[。！？!?，]+','',text)==re.sub(r'[。！？!?，]+','',row)
        assert not re.search(r'[。！？!?].*\w', row),row
    with patch.dict(os.environ,{'TTS_KEEP_JOINED':'0'}):assert s._tts_robust_candidates(text)[0]==rows[0]
 for text,frames in [('请帮忙打开，',80),('如果天气好。',80),('请把风扇关闭。',30),('请介绍一下。',40),('请你想一下再回答。',40),('请记住这些数字。',40),('怎么开门？',12),('明天放假。',46)]:assert s._text_endpoint_decision(text)[1]==frames,text
print('PASS',arm,'retry contents & endpoint classes')
