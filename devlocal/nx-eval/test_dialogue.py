"""Exercise actual HTTP payload construction, transaction isolation, and fresh sessions offline."""
import asyncio,copy,json,os,sys
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
import numpy as np
from asr.test_long import FakeClient
from llm import test_turn_commit as tx
from assemble_dialogue import PROMPTS
import history_probe as hp

async def exercise(arm,style):
    cfg=json.loads(Path(arm+'.json').read_text());cfg['GW_LLM_TEMPERATURE']='0'
    v=tx.gateway(Path('apps',cfg['APP_VARIANT'],'gateway/session_orchestrator.py'))
    v.__init__.__globals__.update(np=np,httpx=NS(AsyncClient=FakeClient,Timeout=lambda *a,**kw:None))
    with patch.dict(os.environ,cfg,clear=True):
        def fresh(**opts):return v(None,NS(hop_size=256,sample_rate=16000),'asr','llm','tts',**opts)
        a=fresh(); assert a.system_prompt==PROMPTS[style.rstrip('1')] and not a._use_kv
        assert fresh(system_prompt='external').system_prompt=='external'
        init=copy.deepcopy(a.history);assert init==[dict(role='system',content=a.system_prompt)]
        assert fresh()._kv_id!=a._kv_id
        params=dict(hp.PARAMS,repetition_penalty=1.0 if style.endswith('1') else 1.05)
        count=0
        for key,hist,*_ in hp.fixtures():
            for path in ('direct','pre','live'):
                s=tx.make_session(v,'ok',False);s.history=copy.deepcopy(init+hist[:-1]);s._client.calls.clear()
                for attr in ('temperature','top_p','top_k','repetition_penalty'):
                    setattr(s,'_gw_llm_'+attr,getattr(a,'_gw_llm_'+attr))
                with patch.object(tx,'QUESTION',hist[-1]['content']):
                    await asyncio.wait_for(tx.replay(s,path),2)
                assert s._client.calls==[dict(params,messages=init+hist)],(arm,key,path,s._client.calls)
                assert s.history==init+hist+[dict(role='assistant',content=tx.ANSWER)]
                count+=1
        assert a.history==fresh().history==init
        await tx.exercise(v,True)
        print('PASS',arm,count,'full payloads')
if __name__=='__main__':
    for arm in sys.argv[1:] or ['Dialog'+k for k in ('C','R','S','W1','G','G1')]:
        asyncio.run(exercise(arm,arm.removeprefix('Dialog') if arm.startswith('Dialog') else 'W'))
