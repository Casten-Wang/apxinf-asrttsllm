"""Regression tests for the shadow diff and Z virtual attempts. Run independently."""
import asyncio
from contextlib import redirect_stdout
from io import StringIO
import json
import os
import unittest
from unittest.mock import patch
import numpy as np
import quiet as qt


class Simulated:
    def __init__(self,request,frames,complete):
        self.request=json.dumps(request).encode()+b'\n';self.frames=frames;self.complete=complete
        self.audio=[]
    def recv(self,n):return self.request
    def sendall(self,data):self.audio.append(bytes(data))
    def speak_stream(self,text,sink,max_seconds):
        for p in self.frames:sink(np.frombuffer(p,'<i2').astype(np.float32)/32767)
        return dict(complete=self.complete)


def invoke(shadow,frames,writer=False,complete=True,protocol=True):
    w=qt.W;req=dict(text='甲。',completion_v1=protocol,stop_silence_v1=[.01,640,1200]);c=Simulated(req,frames,complete)
    out=StringIO()
    with patch.dict(os.environ,dict(TTS_STOP_SILENCE='1',TTS_COMPLETION_V1='1',TTS_QUIET400_SHADOW=shadow),clear=True),redirect_stdout(out):
        status=w['serve_one'](c,c,w['PcmWriter']() if writer else None)
    return status,c.audio,out.getvalue()


class Shadow(unittest.TestCase):
    def test_diff(self):
        self.assertEqual(qt.diff(),qt.PATCH.read_text())
        compile(qt.modified(),str(qt.SOURCE),'exec')

    def test_all_real_packets_unchanged(self):
        _,bank,_,_=qt.q.collect({})
        for name,p in bank.items():
            for writer in (True,False):
                a=invoke('0',p[0],writer,p[3]==b'Q1OK');b=invoke('1',p[0],writer,p[3]==b'Q1OK')
                self.assertEqual(a[:2],b[:2],name)
                self.assertNotIn('[quiet400]',a[2])
                self.assertEqual('[quiet400]' in b[2],qt.measured_prefix(p)['flag'])

    def test_boundaries(self):
        for amp,flag in [(16,True),(-16,True),(-32768,False),(17,False)]:
            x=np.zeros(9600,dtype='<i2');x[0]=amp
            s=qt.W['QuietPrefixShadow'](.01,640,1200);s.observe(x[:3840]);s.observe(x[3840:])
            self.assertEqual(s.at400 is not None,flag)
        wrong=qt.z.attempt(bytes(700*48),sizes=(150,250))[0]
        self.assertNotIn('[quiet400]',invoke('1',wrong)[2])
        silent=qt.z.attempt(bytes(700*48))[0]
        self.assertNotIn('[quiet400]',invoke('1',silent,protocol=False)[2])
        self.assertEqual(invoke('1',silent)[0],b'Q1ST')

    def test_late_onset_and_no_eos(self):
        frames=qt.z.attempt(bytes(440*48)+qt.z.tone(300))[0]
        for complete,trailer in [(False,b'Q1NO'),(True,b'Q1OK')]:
            status,_,log=invoke('1',frames,True,complete)
            self.assertEqual(status,trailer);self.assertIn('later_strong=1',log)

    def test_gateway_counterfactual(self):
        d=asyncio.run(qt.compare());rows=d['rows']
        self.assertEqual(len(rows),68)
        self.assertEqual(sum(v['flag'] for v in rows.values()),11)
        self.assertTrue(all(v['stop']=='no-onset' for v in rows.values() if v['flag']))
        self.assertEqual(sum(v['would_drop_at_400'] for v in rows.values()),11)
        self.assertEqual(rows['langT23/joined']['short_deadline'],'failed')
        self.assertEqual(rows['numbersT23/money_spoken']['short_deadline'],'failed')
        self.assertEqual(sum(v['original']['status']=='unknown' for v in rows.values()),7)
        gains=[v for v in rows.values() if v['first_gain_ms']]
        self.assertEqual((len(gains),len({v['text'] for v in gains})),(4,2))
        self.assertTrue(all(159<v['first_gain_ms']<160 for v in gains))
        for v in gains:
            self.assertEqual(v['experimental']['stops'],[[1,1,'quiet400']])
            self.assertEqual(v['original']['stops'],[[1,2,'no-onset']])
        x=d['counterexample'];self.assertNotEqual(x['original']['tts_text'],x['experimental']['tts_text'])


if __name__=='__main__':unittest.main()
