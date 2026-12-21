"""Offline playback and identity tests. No model, requests, device or run writes."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

import audit as a
import tts_probe

HERE = Path(__file__).resolve().parent
HEADER = '[q3tts] ready in 1s sr=24000\n[q3tts] listening on 127.0.0.1:18404\n'


def packet(levels,sizes,arrivals):
    x = np.repeat(np.asarray(levels,dtype='<i2'),240)
    parts = [y.tobytes() for y in np.split(x,np.cumsum(sizes)[:-1])]
    return x,tts_probe.measure(parts,arrivals,arrivals[-1]+.1)


def block(text, code=439, switch=False, complete=True):
    new = 439 if switch else code
    change = f'[tts-onset] original={code} next={new} margin=0.125\n' if switch else ''
    return (f'[qwen3-tts] prefill code={code}\n'+change+
            f'[qwen3-tts] frame0 codes: [{new}, 7, 8]\n'
            f'[q3tts] text={text[:24]!r} chunks=1 first=10.0ms total=20.0ms complete={complete}\n')


class Timing(unittest.TestCase):
    def test_playback_clock(self):
        # 100 ms before first sound. Packet 2 arrives 20 ms late, packet 3
        # arrives another 60 ms late raw (70 ms late with the detection gate).
        x,r=packet([0]*10+[900]*10,[1440,1440,1920],[15.,95.,215.])
        t=a.timing(x,r)
        self.assertEqual((t['first_ms'],t['detect_ms'],t['raw_onset_ms'],t['trim_onset_ms']),(15,95,135,125))
        # At trim, 50 ms (30 ms preroll + 20 ms active) remain at 95 ms.
        self.assertEqual((t['raw_stall_ms'],t['trim_stall_ms'],t['raw_audible_stall_ms']),(80,70,60))
        self.assertEqual((t['raw_stalls'],t['trim_stalls'],t['cut_ms']),(2,1,70))

    def test_gate_and_sustained(self):
        # Raw samples may start before an entire 10 ms window is available.
        x,r=packet([900]+[0]*5+[900]*3,[120,1320,720],[20.,50.,180.])
        t=a.timing(x,r)
        self.assertEqual((t['raw_onset_ms'],t['detect_ms'],t['trim_onset_ms']),(20,50,50))
        self.assertEqual((t['raw_sustained_ms'],t['trim_sustained_ms']),(180,180))
        self.assertEqual(t['sustained_lead_ms'],60)
        x,r=packet([0,0,0,0,900,0],[960,480],[1.,200.])
        t=a.timing(x,r)
        self.assertEqual(t['raw_onset_ms'],200)
        self.assertEqual(t['trim_onset_ms'],230)
        self.assertIsNone(t['trim_sustained_ms'])

    def test_silence_clipping_edges(self):
        x,r=packet([327]*3,[720],[1.])
        t=a.timing(x,r)
        self.assertTrue(t['silent'])
        self.assertIsNone(t['trim_onset_ms'])
        self.assertIsNone(t['trim_stall_ms'])
        levels=[150,180,0,0,0,328]+[0]*120+[-32768,32767]+[0]*121
        x,r=packet(levels,[len(levels)*240],[10.])
        t=a.timing(x,r)
        self.assertEqual((t['active_ms'],t['weak_before_cut_ms'],t['long_gaps'],t['tail_ms']),(30,20,1,1210))
        self.assertEqual(t['inner_max_ms'],1200)
        self.assertEqual(t['clipped_samples'],480)

    def test_forged_clocks(self):
        x,r=packet([900]*4,[480,480],[15.,45.])
        for fields in [dict(first_ms=0),dict(arrivals_ms=[50.,15.]),dict(packet_samples=[480,300]),dict(total_ms=float('nan'))]:
            with self.assertRaises(ValueError): a.timing(x,dict(r,**fields))


class Logs(unittest.TestCase):
    def test_codes(self):
        texts={'a':'甲','b':'乙','c':'丙'}
        log=HEADER+block('甲',468,True)+block('丙',468,False,False)
        rs=a.logs(log,texts,[])
        self.assertEqual(list(rs),['a','c'])
        self.assertEqual((rs['a']['original_code'],rs['a']['frame0'],rs['a']['margin']),(468,439,.125))
        self.assertFalse(rs['c']['complete'])
        for bad in [log+block('丙'),log.replace('next=439','next=999'),log.replace('24000','16000'),
                    HEADER+block('丙')+block('甲'),HEADER+block('外')]:
            with self.assertRaises(ValueError): a.logs(bad,texts,[])

    def test_weighted_and_confusion(self):
        self.assertEqual(a.weighted([dict(total_ms=10,audio_ms=50),dict(total_ms=20,audio_ms=250)]),.1)
        rows=[dict(valid=True,switched=s,key=str(i),original_code=c,silent=l is None,lead_ms=l)
              for i,(s,c,l) in enumerate([(False,468,None),(False,468,640),(False,468,639),
                                          (False,439,None),(True,468,20)])]
        self.assertEqual(a.confusion(rows,False)['fp'],['1','2'])
        self.assertEqual(a.confusion(rows,True),dict(tp=['0','1'],fp=['2'],fn=['3'],tn=[],excluded=['4']))


class Holdout(unittest.TestCase):
    def test_holdout_and_corruption(self):
        with tempfile.TemporaryDirectory(dir=HERE) as tmp:
            root=Path(tmp)/'fake'
            items=a.heldout.frozen()['items']
            def fake(port,text):
                if text==items[3]['text']:raise EOFError('injected')
                level=0 if text==items[1]['text'] else 2000
                return [np.full(4800,level,dtype='<i2').tobytes()],[10.],20.
            with redirect_stdout(io.StringIO()): self.assertEqual(a.heldout.run(root,18404,fake),2)
            (root/'tts.log').write_text(HEADER+''.join(block(t['text'],468,i==0,i!=2) for i,t in enumerate(items) if i!=3))
            (root/'env.json').write_text(json.dumps(dict(QWEN3_TTS_LIB_DIR='lib',APXINF_TTS_ZH_ONSET='1')))
            (root/'invocation.json').write_text(json.dumps(dict(arm='fake',commands=['tts/heldout.py'],app='app')))
            (root/'sha.json').write_text(json.dumps({'/tts/'+fn:a.digest(a.TTS/fn) for fn in ('heldout.py','tts_probe.py')}))
            r=a.read(root/'results.json')['rows'][0]
            heard=items[0]['text'][1:]
            rec=dict(kind='tts',run=str(root),tag=r['key']+'_0',round=0,group=r['key'],pcm_sha256=r['sha256'],
                     ref=items[0]['text'],heard=heard,status='ok',chunks=[dict(start_sample=0,end_sample=4800,
                      stopped_reason='eos',text=heard)])
            rb=root/'readback.jsonl'
            rb.write_text(json.dumps(rec)+'\n')
            doc=a.build([root],[rb]);s=doc['arms'][0]['summary']
            self.assertEqual((s['success'],s['expected'],s['valid'],s['head_deletions']),(45,48,47,1))
            self.assertEqual(s['worker_silence'],dict(complete_active=45,complete_silent=1,incomplete_active=1,unknown_missing=1))
            self.assertIsNone(s['rtf_all'])
            a.export(doc,Path(tmp)/'report')
            rb.write_text(json.dumps(dict(rec,ref='different'))+'\n')
            self.assertEqual(a.build([root],[rb])['arms'][0]['summary']['readbacks'],0)
            (root/'pcm'/(rec['tag']+'.pcm')).write_bytes(b'\0\0')
            with self.assertRaisesRegex(ValueError,'PCM'): a.build([root],[])


if __name__=='__main__': unittest.main()
