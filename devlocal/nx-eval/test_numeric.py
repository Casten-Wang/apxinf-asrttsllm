"""Replay streamed text through real splitter, cleaning and all retry candidates."""
import ast, json, os, sys, re, random
from typing import List
from pathlib import Path
from unittest.mock import patch

def load(arm):
    cfg=json.loads(Path(arm+'.json').read_text());gw=Path('apps')/cfg['APP_VARIANT']/'gateway'
    ns={'List':List,'re':re,'os':os}
    exec(compile((gw/'clause_splitter.py').read_text(),'splitter','exec'),ns)
    c=next(n for n in ast.parse((gw/'session_orchestrator.py').read_text()).body if getattr(n,'name',None)=='VoiceSession')
    c.body=[n for n in c.body if getattr(n,'name',None) in '_make_clause_splitter _tts_sanitize_text _tts_clause_base _tts_robust_candidates _tts_robust_clean_text _tts_clause_candidates _tts_clause_text _tts_terminal_safe _tts_punct_clean'.split()]
    exec(compile(ast.Module(body=[c],type_ignores=[]),'gateway','exec'),ns)
    env=dict(x.split('=',1) for x in Path('B.env').read_text().splitlines() if x);env.update(TTS_PUNCT_DEDUP='1');env.update(cfg)
    return ns['VoiceSession'](),env

def check(arm):
    s,cfg=load(arm);rng=random.Random(1833);checked=cases=0
    with patch.dict(os.environ,cfg,clear=True):
        for text in ['-5度。','3.14元。','明天，-7度。','气温为-3.5度。','9:35发车。']:
            print(arm,text,s._tts_robust_candidates(text))
        for token in ('-5','−12.5','-0.37%','9:35','12：30','3.14','+25','G102','1,250.50','2026-12-18','33%','5/8','400-123-4567','15℃','09:03:21','1.5倍'.rstrip('倍')):
            for start in ['', '明天，','金额是','第一段。时间为','请记录一下','我说的数字是，这个数是','测试' * 25]:
                text=start+token+'左右。请保持不变。'
                for step in [1,2,3,5,8,100,0,0]:
                    split=s._make_clause_splitter();clauses=[];i=0
                    while i<len(text):
                        k=step or rng.randint(1,7);clauses+=split.feed(text[i:i+k]);i+=k
                    clauses.append(split.flush());cases+=1
                    found=[c for c in clauses if token in c];assert len(found)==1,(token,step,clauses)
                    for candidate in s._tts_robust_candidates(found[0]):
                        checked+=1; assert candidate.count(token)==1,(token,found,candidate)
        assert s._tts_sanitize_text('1. 第一步。')=='第一步。'
        assert s._tts_sanitize_text('- 项目。')=='项目。'
        print('PASS',arm,cases,'streams',checked,'retry variants')
if __name__=='__main__':check(sys.argv[1])
