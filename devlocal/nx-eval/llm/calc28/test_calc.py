"""Apply calc.patch only inside a temporary Noise26 copy. No network or inference."""
import asyncio
import copy
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch, AsyncMock

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASE = ROOT / 'apps/Noise26'
FILE = Path('gateway/session_orchestrator.py')
FLAG = 'GW_LOCAL_CALC'
sys.path.insert(0, str(ROOT / 'dialogue/capability'))
from test_capability import load, new, fixture, history, tx

QUESTION = '请帮我算一下三百零五 减去 9等于多少？'
ANSWER = '等于二百九十六。'
REJECT = [
    '', '加一', '一加', '一加几', '10-12', '12/6', '2×4', '3*4', '10-12？', '1.5 + 3', '1,000+3',
    '01+1', '七除以三', '1÷0', '零除以零', '二除四', '求一半', '9加-3', '负十加三', '2+3+5',
    '第2+3页', '2+3元', '2加3摄氏度', '1加2等于三吗？', '三加五等于', '2+3=6', '二加三是五。',
    '不要算二加三', '如果二加三等于多少', '复述“二加三”', '解释二加三的推导过程', '“二加三”',
    '请翻译二加三', '替我发短信二加三', '算一下三加四然后打开灯', '先算二加三', '算二加一\n听一下',
    '10000加1', '三万加一', '一百二加三', '二三加七', '百加二', '十十减六', '一十加五', '一千零一百减一',
    '一百零十加二', '三千三加一', '二百三十零加一', '零一加一', '二2加六', '2加两百',
    '五减二，不对，是三。', '2**3', '2//3', '__import__("os")', '3' * 10000 + '+1', '三加二等于几，列出步骤。',
]


def checksums(directory):
    return {p.relative_to(directory):hashlib.sha256(p.read_bytes()).digest() for p in directory.rglob('*') if p.is_file()}


class Calculation(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        if not __debug__: raise RuntimeError('Run without -O so fixture assertions stay enabled')
        cls.before = checksums(BASE)
        tmp = tempfile.TemporaryDirectory(dir=HERE)
        cls.addClassCleanup(tmp.cleanup)
        app = Path(tmp.name) / 'Noise26'
        shutil.copytree(BASE,app)
        status = subprocess.run(['patch','-f','-F0','-p1','-i',str(HERE/'calc.patch')], cwd=app,
                                stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,check=True)
        assert not any(word in status.stdout.lower() for word in ('offset','fuzz','failed','reject'))
        after = checksums(app)
        assert after.keys()==cls.before.keys() and [k for k in after if after[k]!=cls.before[k]]==[FILE]
        compile((app/FILE).read_text(),str(FILE),'exec')
        config = json.loads((ROOT/'N26v.json').read_text())
        env = patch.dict(os.environ,{**fixture.ENV,**config,FLAG:'1','LLM_PID_FILE':'','APP_VARIANT':str(app)},clear=True)
        env.start()
        cls.addClassCleanup(env.stop)
        cls.V = load(app)
        cls.ns = cls.V.__init__.__globals__

    @classmethod
    def tearDownClass(cls):
        assert cls.before==checksums(BASE)

    def test_explicit_operands_and_boundaries(self):
        calc = new(self.V)._calc
        for text,op,answer in [
            (QUESTION,'subtract',ANSWER),('零加零','add','等于零。'),('一千零一十加一','add','等于一千零一十一。'),
            ('十加九','add','等于十九。'),('二十一减去三十一','subtract','等于负十。'),
            ('请问 9 + 25 是多少？','add','等于三十四。'),('请算 18 - 99','subtract','等于负八十一。'),
            ('三乘以一百零一','multiply','等于三百零三。'),('三十六除以九等于几？','divide','等于四。'),
            ('请计算 52 / 4','divide','等于十三。'),('0÷12','divide','等于零。'),('1＋十=','add','等于十一。'),
            ('一百乘一百','multiply','等于一万。'),('计算1001×10','multiply','等于一万零一十。'),
            ('9999乘以9999','multiply','等于九千九百九十八万零一。'),('请你算算 250 * 44','multiply','等于一万一千。')]:
            with self.subTest(text=text): self.assertEqual(calc(text),(op,answer))
        for text in REJECT:
            with self.subTest(text=text[:32]): self.assertIsNone(calc(text))

    def test_operand_roundtrip_and_random_arithmetic(self):
        calc = new(self.V)._calc
        spoken = self.ns['_calc_spoken']
        for i in range(10000):
            self.assertEqual(self.ns['_calc_operand'](spoken(i)),i)
            self.assertEqual(calc(spoken(i)+'加零'),('add','等于'+spoken(i)+'。'))
        rand = random.Random(28)
        for _ in range(500):
            a,b = rand.randrange(10000),rand.randrange(1,10000)
            for op,kind,result in [('加上','add',a+b),('减去','subtract',a-b),('乘以','multiply',a*b),
                                   ('除以','divide',a//b if a%b==0 else None)]:
                expected = (kind,'等于'+spoken(result)+'。') if result is not None else None
                self.assertEqual(calc(f'请计算{a}{op}{b}等于多少？'),expected)
                self.assertEqual(calc(spoken(a)+op+spoken(b)),expected)

    def test_recorded_coverage(self):
        calc = new(self.V)._calc
        catalog = json.loads((ROOT/'catalog.json').read_text())
        sources = {'catalog':[(r['id'],r['ref']) for r in catalog]}
        for name in ('warm14B-common','warm17C-common'):
            raw = [json.loads(line) for line in (ROOT/'runs'/name/'voice.jsonl').read_text().splitlines()]
            sources[name]=[(r['id'],s) for r in raw for s in r['asr']]
        for name,pairs in sources.items():
            hits = [(k,calc(text)) for k,text in pairs if calc(text)]
            print(name,len(pairs),hits)
            self.assertEqual(hits,[('n03_math_question',('add','等于五百七十九。'))])

    async def test_disabled_custom_and_other_routes(self):
        for flag in (None,'0','true','2','1'):
            for custom in (False,True):
                with patch.dict(os.environ,{}):
                    if flag is None: os.environ.pop(FLAG,None)
                    else: os.environ[FLAG]=flag
                    s = new(self.V,**({'system_prompt':'请把输入翻译成法语'} if custom else {}))
                    enabled = flag=='1' and not custom
                    self.assertEqual(bool(s._calc),enabled)
                    if not enabled:
                        await history.turn(s,'pre','ok',QUESTION)
                        self.assertEqual(s.ws.finals[0]['text'],tx.ANSWER)
                        self.assertNotIn('reply_source',s.ws.finals[0])
                        self.assertEqual(s._client.calls[0]['messages'][-1]['content'],QUESTION)
        with patch.dict(os.environ,{'GW_DIALOGUE_PROMPT':'原样复述','GW_VOICE_BRIEF':'0'}):
            self.assertIsNone(new(self.V)._calc)
        for text in ('不是，帮我解释二加三','三除以零','三除以二','“三加七”'):
            s = new(self.V)
            await history.turn(s,'direct','ok',text)
            self.assertEqual(s._client.calls[0]['messages'][-1]['content'],text)
        s = new(self.V)
        await history.turn(s,'direct','ok','打开灯')
        self.assertEqual(s.ws.finals[0]['reply_source'],'local_no_tool')
        self.assertEqual(s._barge_route('别讲了。')[0],'stop')

    def assert_local(self,s):
        self.assertFalse(s._client.calls)
        final, = s.ws.finals
        self.assertEqual(final['text'],ANSWER)
        delta, = [e for e in s.ws.events if e['type']=='llm_delta']
        self.assertEqual(delta['delta'],ANSWER)
        for event in [delta,final,final['metrics'],*s.emitted,*(e for e in s.ws.events if e['type']=='metrics')]:
            self.assertEqual(event['reply_source'],'local_calculation')
            self.assertEqual(event['calculation_op'],'subtract')
            self.assertIs(event['llm_generated'],False)
            self.assertIs(event['tool_executed'],False)
            self.assertNotIn('llm_usage',event)
            self.assertIsNone(event.get('llm_ttft_ms'))
            self.assertNotIn('unavailable_action',event)
        self.assertEqual([e['text'] for e in s.ws.events if e['type']=='tts_clause'],[ANSWER])
        self.assertEqual(s.emitted,[final['metrics']])
        return final['metrics']

    async def test_history_audio_and_next_request(self):
        for kv in (False,True):
            for notice in ('0','1'):
                for case in ('ok','empty','incomplete','stall','exception','short_body'):
                    s = new(self.V,kv)
                    original = copy.deepcopy(s.history)
                    with patch.dict(os.environ,{history.GATE:notice}):
                        await history.turn(s,'direct',case,QUESTION)
                    metrics = self.assert_local(s)
                    user = {'role':'user','content':QUESTION}
                    expected = [original[0],*original[3:],user]
                    if case=='ok':
                        self.assertEqual(b''.join(s.ws.audio),fixture.ALL)
                        expected.append({'role':'assistant','content':ANSWER})
                    elif notice=='1':
                        expected.append(history.NOTICE)
                        self.assertEqual(metrics['history_status'],'user_with_audio_notice')
                    else:
                        expected = original
                        self.assertTrue(metrics['history_uncommitted'])
                    self.assertEqual(s.history,expected)
                    if kv: self.assertEqual(s._kv_turn,0)
                    await history.turn(s,'live','ok',history.NEXT)
                    req, = s._client.calls
                    self.assertEqual(req['messages'][-3:-1],expected[-2:])
                    if kv:
                        self.assertTrue(req['kv_reset'])
                        self.assertEqual(req['kv_turn'],1)
                        self.assertNotEqual(req['kv_session_id'],'A')
                    else: self.assertNotIn('kv_turn',req)

    async def test_cancel_stale_and_transport(self):
        for case in ('ok','incomplete'):
            for fault in ('cancel','epoch','owner','key','final','pcm'):
                s = new(self.V)
                original = copy.deepcopy(s.history)
                if fault in ('final','pcm'):
                    if fault=='final': s.ws.fail=True
                    else: s.ws.send_bytes = AsyncMock(side_effect=ConnectionError('audio failed'))
                    with self.assertRaises(ConnectionError): await history.turn(s,'direct',case,QUESTION)
                    self.assertFalse(s.ws.finals)
                else:
                    s.ws.block=True
                    task=asyncio.create_task(history.run_turn(s,'direct',case,QUESTION))
                    await asyncio.wait_for(s.ws.enter.wait(),timeout=2)
                    self.assertEqual(s.history,original)
                    if fault=='cancel':
                        s.epoch+=1
                        await s._cancel_active('client_barge_in')
                        self.assertTrue(task.cancelled())
                        self.assertFalse(s.ws.finals)
                    else:
                        if fault=='epoch': s.epoch+=1
                        if fault=='owner': s._active_task=asyncio.current_task()
                        if fault=='key': s._kv_request()
                        s.ws.release.set()
                        await task
                self.assertEqual(s.history,original)
                self.assertEqual(s._tts_inflight,0)
                self.assertFalse(s._client.calls)
                if fault=='key': self.assertEqual((s._kv_id,s._kv_turn),('A',18))
                else:
                    self.assertNotEqual(s._kv_id,'A')
                    self.assertEqual(s._kv_turn,0)

    async def test_provisional_to_final(self):
        quoted = '“'+QUESTION+'”'
        ambiguous = '十二除以五'
        second = '九乘以十'
        for initial,final in [(QUESTION,QUESTION),(QUESTION,quoted),(quoted,QUESTION),(quoted,quoted),
                              (QUESTION,second),(ambiguous,second),(second,ambiguous),('3.4+5','34+5')]:
            for buffered in (False,True):
                s = new(self.V)
                old = copy.deepcopy(s.history)
                async def frames(clause,*args,**kw):
                    yield fixture.PFX if clause==tx.ANSWER else fixture.ALL
                s._tts_stream_clause=frames
                s._spec_asr_epoch=s.epoch
                s._spec_task=asyncio.get_running_loop().create_future()
                s._spec_task.set_result({'text':initial})
                s._maybe_start_spec_turn()
                spec=s._spec_turn
                self.assertEqual(spec is None, bool(s._calc(initial)))
                if spec and buffered: await asyncio.gather(spec.llm_task,spec.tts_task)
                self.assertFalse(s.ws.events or s.ws.audio)
                self.assertEqual(s.history,old)
                if spec is None:
                    self.assertFalse(s._client.calls)
                    self.assertEqual((s._kv_id,s._kv_turn),('A',16))
                s.epoch+=1
                expected=s._calc(final)
                if spec and expected:
                    self.assertEqual(s._spec_adopt_ok(spec,final,s.epoch),(False,'local_calculation'))
                future=asyncio.get_running_loop().create_future()
                future.set_result({'text':final,'asr_ms':133.25})
                s._active_task=asyncio.current_task()
                log=[]
                with patch.dict(self.ns,{'print':lambda *args,**kw:log.append(' '.join(map(str,args)))}):
                    await s._run_full_turn([],s.epoch,time.perf_counter()-.41,'offline',future,spec)
                self.assertIsNone(s._spec_turn)
                self.assertEqual([e['text'] for e in s.ws.events if e['type']=='asr_final'],[final])
                reply,=s.ws.finals
                m=reply['metrics']
                self.assertEqual(m['asr_ms'],133.25)
                self.assertTrue(any(('[gw] local_reply at=' if expected else '[gw] llm_start at=') in line for line in log))
                if expected:
                    self.assertEqual((m['reply_source'],m['calculation_op'],reply['text']),('local_calculation',*expected))
                    self.assertEqual(b''.join(s.ws.audio),fixture.ALL)
                    self.assertEqual(s._kv_turn,0)
                    self.assertFalse(any(e.get('delta')==tx.ANSWER for e in s.ws.events))
                    self.assertEqual(m.get('spec_discard',0),int(bool(spec)))
                    self.assertFalse(m.get('spec_adopt'))
                    self.assertNotIn('llm_usage',m)
                    self.assertTrue(all(r['messages'][-1]['content']==initial!=final for r in s._client.calls))
                else:
                    self.assertEqual(reply['text'],tx.ANSWER)
                    self.assertNotIn('reply_source',m)
                    self.assertEqual(b''.join(s.ws.audio),fixture.PFX)
                    self.assertEqual(m.get('spec_adopt',0),int(initial==final))
                self.assertEqual(s.history[-2:],[{'role':'user','content':final},{'role':'assistant','content':reply['text']}])


if __name__=='__main__': unittest.main(verbosity=2)
