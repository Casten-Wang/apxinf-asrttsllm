"""Offline recovery probe tests. Run python3 -B test_recovery.py -v."""
import asyncio
import json
import struct
import unittest
from unittest.mock import patch

import numpy as np

import recovery as rec

REFS={rec.STORY:'请用三句话讲一个关于小猫的故事。',rec.FOLLOW:'今天天气怎么样？'}


def packet(epoch,duration=150,value=3200):
    return struct.pack('<II',epoch,24000)+np.full(duration*24,value,dtype='<i2').tobytes()


class Playback(unittest.TestCase):
    def test_schedule_and_stop(self):
        tr=rec.Trace('p_stop')
        tr.event(20,dict(type='state',state='speaking',epoch=1))
        tr.packet(100,packet(1,300))
        tr.packet(115,packet(1,100))
        self.assertEqual(tr.head,520)
        self.assertFalse(tr.played(100,320,1).any())
        self.assertFalse(tr.active(299))
        self.assertTrue(tr.active(300))
        tr.event(320,dict(type='barge_in',epoch=2,reason='speech_barge_in'))
        self.assertEqual(tr.cut()['cancelled_queue_ms'],200)
        self.assertTrue((tr.played(310,160,1)==3200).all())
        self.assertFalse(tr.played(320,4000,1).any())
        tr.packet(322,packet(1))
        self.assertFalse(tr.row['timeline'][-1]['accepted'])
        self.assertEqual(tr.head,320)
        tr.event(350,dict(type='state',state='speaking',epoch=3))
        tr.packet(365,packet(3,20))
        self.assertEqual(tr.head,405)
        tr.packet(455,packet(3,50))
        self.assertEqual(tr.head,525)

    def test_silent_window_and_delayed_start(self):
        tr=rec.Trace('p_stop')
        tr.event(20,dict(type='state',state='speaking',epoch=1))
        tr.packet(100,packet(1,190))
        tr.packet(120,packet(1,150,0))
        tr.packet(140,packet(1,100))
        self.assertFalse(tr.active(321))
        self.assertTrue(tr.active(475))

    def test_packet_validation(self):
        tr=rec.Trace('echo')
        for msg in (b'',packet(3)[:-1],struct.pack('<IIh',1,16000,0)):
            with self.assertRaises(ValueError):
                tr.packet(1,msg)
        with self.assertRaises(ValueError):
            tr.event(1,dict(type='barge_in'))
        self.assertIn('no_injection',tr.assess(REFS)['issues'])


class Gateway:
    """In-memory transport. Advance phases only after seeing the matching input."""
    def __init__(self,tr,cut,mode):
        self.tr=tr
        self.cut=cut
        self.mode=mode
        self.queue=asyncio.Queue()
        self.emit('ready',0)
        self.sent=set()

    def emit(self,kind,epoch,**fields):
        self.queue.put_nowait(json.dumps(dict(type=kind,epoch=epoch,**fields)))

    async def recv(self):
        return await self.queue.get()

    def reply(self,epoch,follow=False):
        mode=self.mode
        if not follow and mode=='missing_asr':
            self.emit('state',2,state='idle')
            return
        if not follow and mode=='busy':
            return
        if not follow and mode=='stale':
            self.queue.put_nowait(packet(1,40))
            self.emit('llm_delta',1,delta='旧')
            self.emit('llm_final',1,text='旧回答')
        if follow and mode=='stale_follow':
            self.queue.put_nowait(packet(epoch-1,40))
        self.emit('state',epoch,state='speaking')
        if not follow and mode=='pcm_first':
            self.queue.put_nowait(packet(epoch))
        text='今天天气怎么样' if follow and mode!='wrong_follow' else '停一下。'
        self.emit('asr_final',epoch,text=text)
        self.queue.put_nowait(packet(epoch,2000,0 if not follow and mode=='silent' else 3200))
        if not follow and mode=='old_final':
            self.emit('llm_final',1,text='旧回复')
        else:
            self.emit('llm_final',epoch,text='回复')
        if follow or mode!='missing_idle':
            self.emit('state',epoch,state='idle')

    async def send(self,data):
        assert isinstance(data,bytes) and len(data)<=512
        r=self.tr.row
        if 'story_end_ms' in r and 'story' not in self.sent:
            self.sent.add('story')
            if self.mode=='malformed':
                self.queue.put_nowait(b'bad')
                return
            self.emit('asr_final',1,text=REFS[rec.STORY])
            self.emit('state',1,state='speaking')
            self.queue.put_nowait(packet(1,2100,0 if self.mode=='no_voice' else 3200))
        if 'inject_order' in r and self.cut and 'cut' not in self.sent:
            self.sent.add('cut')
            self.emit('barge_in',2,reason='speech_barge_in')
            self.emit('state',2,state='listening')
        if 'inject_end_ms' in r and 'response' not in self.sent:
            self.sent.add('response')
            if self.cut:
                self.reply(3)
            else:
                self.emit('llm_final',1,text='小猫回到了家。')
                self.emit('state',1,state='idle')
        if 'follow_end_ms' in r and 'follow' not in self.sent:
            self.sent.add('follow')
            self.reply(4 if self.cut else 2,True)


async def simulate(key='p_stop',cut=True,mode='ok'):
    tr=rec.Trace(key)
    ws=Gateway(tr,cut,mode)
    clock=[0.]
    tr.now=lambda:clock[0]
    sleep=asyncio.sleep
    async def tick(sec):
        clock[0]+=sec*1000
        await sleep(0)
    audio={rec.STORY:b'\x11\x00'*1600,key:b'\x22\x00'*1040,rec.FOLLOW:b'\x33\x00'*1600}
    with patch.object(asyncio,'sleep',tick):
        await rec.session(ws,tr,audio)
    tr.assess(REFS)
    json.dumps(tr.row,allow_nan=False)
    return tr


class Conversations(unittest.TestCase):
    def run_case(self,*args,**kwargs):
        return asyncio.run(simulate(*args,**kwargs)).row

    def test_cut_waits_for_drained_successor_and_follow(self):
        r=self.run_case()
        self.assertTrue(r['passed'],r['issues'])
        self.assertEqual(r['response']['epoch'],3)
        self.assertIsNotNone(r['response']['idle_ms'])  # last event before follow_order
        self.assertEqual(r['follow']['epoch'],4)
        self.assertTrue(r['follow_ok'])
        self.assertGreaterEqual(r['follow_after_drain_ms'],200)
        self.assertGreaterEqual(r['inject_after_onset_ms'],180)
        self.assertGreater(r['cancelled_queue_ms'],0)
        self.assertEqual(r['stale_packets'],0)
        self.assertGreater(r['response']['onset_ms'],r['response']['pcm_ms'])

    def test_acknowledgement_and_echo_continue(self):
        for key in ('b_en','echo'):
            with self.subTest(key=key):
                tr=asyncio.run(simulate(key,False))
                r=tr.row
                self.assertTrue(r['passed'],r['issues'])
                self.assertEqual(r['response']['epoch'],1)
                self.assertEqual(r['follow']['epoch'],2)
                if key=='echo':
                    self.assertEqual(len(tr.injected),64*512)
                    self.assertTrue((np.frombuffer(tr.injected,'<i2')==804).all())

    def test_false_cut_and_missed_cut_still_follow(self):
        for key,cut,issue in [('b_en',True,'false_cut'),('echo',True,'false_cut'),('p_stop',False,'missed_cut')]:
            with self.subTest(key=key):
                r=self.run_case(key,cut)
                self.assertIn(issue,r['issues'])
                self.assertFalse(r['passed'])
                self.assertTrue(r['follow_ok'])

    def test_stale_packet_and_text(self):
        r=self.run_case(mode='stale')
        self.assertEqual(r['stale_packets'],1)
        self.assertEqual(r['stale_bytes'],40*48)
        for issue in ('stale_audio','rejected_pcm','stale_text','cancelled_story_finalized'):
            self.assertIn(issue,r['issues'])
        self.assertTrue(r['follow_ok'])

    def test_response_failures(self):
        for mode,issue in [('pcm_first','out_of_order'),('silent','no_audible_pcm'),('old_final','missing_or_multiple_final'),('missing_idle','no_idle')]:
            with self.subTest(mode=mode):
                r=self.run_case(mode=mode)
                self.assertIn(issue,r['response']['issues'])
                self.assertFalse(r['passed'])
                if mode=='missing_idle':
                    self.assertIn('response_timeout',r['issues'])
                    self.assertFalse(r['follow_attempted'])

    def test_timeout_safety(self):
        for mode,follow in [('busy',False),('missing_asr',True)]:
            with self.subTest(mode=mode):
                r=self.run_case(mode=mode)
                self.assertIn('response_asr_timeout',r['issues'])
                self.assertEqual(r['follow_ok'],follow)
                self.assertFalse(r['passed'])
        r=self.run_case(mode='no_voice')
        self.assertIn('onset_timeout',r['issues'])
        self.assertFalse(r['active_at_inject'])

    def test_follow_failure(self):
        for mode,issue in [('wrong_follow','follow_incomplete'),('stale_follow','follow_unexpected_pcm')]:
            r=self.run_case(mode=mode)
            self.assertIn(issue,r['issues'])
            self.assertFalse(r['follow_ok'])

    def test_reader_raises_and_cancels_sender(self):
        with self.assertRaisesRegex(ValueError,'invalid binary'):
            self.run_case(mode='malformed')


if __name__=='__main__':
    unittest.main()
