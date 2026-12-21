"""Real F32 archive plus in-memory corruptions. No synthetic records are saved."""
from copy import deepcopy
import json
import os
import sys
import unittest
import wave
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
import audit as a


class Audit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cwd=Path.cwd()
        try:
            os.chdir(a.ROOT)
            cls.f=a.archive('F32')
        finally:
            os.chdir(cwd)
        cls.run_dir=a.ROOT/'runs/fitF32'
        cls.log=(cls.run_dir/'tts.log').read_text()
        cls.fruit=cls.f['rows'][1]['clauses'][4]

    def test_golden(self):
        self.assertEqual(a.rounded(self.f),json.loads((a.HERE/'F32.json').read_text()))
        s=self.f['summary']
        self.assertEqual((s['clauses'],s['attempts'],s['gaps'],s['quiet_hits']),(16,19,9,0))
        self.assertAlmostEqual(s['total_ms'],1379.43)
        self.assertAlmostEqual(s['total_ms'],s['first_ms']+s['later_ms']+s['within_ms'])
        self.assertEqual(self.f['rows'][4]['clauses'][3]['boundary_ms'],0)
        self.assertAlmostEqual(self.fruit['inside_ms'],96.58)

    def test_bad_worker(self):
        for log in [self.log.replace('stop=no-onset chunks=3','stop=quiet-first-400 chunks=3',1),
                    self.log.replace('stop=no-onset','stop=unknown',1),
                    self.log.replace('[q3tts] gateway','[q3ttsX] gateway',1),
                    self.log+'[qwen3-tts] prefill code=1\n']:
            with self.assertRaises(ValueError): a.worker(log)

    def test_wrong_gw_or_worker(self):
        c=deepcopy(self.fruit)
        c['log'][0]['message']+=' extra'
        with self.assertRaises(ValueError): a.bind(c,c['worker'],'F32')
        c=deepcopy(self.fruit)
        c['worker'][1]['prefix']='错误句子'
        with self.assertRaises(ValueError): a.bind(c,c['worker'],'F32')
        with self.assertRaises(ValueError): a.bind(self.fruit,[],'F32')

    def test_pcm_and_epoch(self):
        raw=json.loads((self.run_dir/'voice.jsonl').read_text().splitlines()[1])
        with wave.open(str(self.run_dir/(raw['tag']+'.wav')),'rb') as w:
            pcm=w.readframes(w.getnframes())
        for bad in [pcm[:-2],bytes(len(pcm))]:
            with self.assertRaises(ValueError): a.prior.split(raw,bad)
        raw['timeline'][0][1]+=1
        with self.assertRaises(ValueError): a.prior.split(raw,pcm)

    def test_tail_cut(self):
        c=deepcopy(self.fruit)
        c['tail_cut']=True
        with self.assertRaises(ValueError): a.bind(c,c['worker'],'F32')
        c['worker'][1]['reason']='stall'
        c['log'].append(dict(message=f"[gw-tts] tail-cut clause=4 attempt=2/5 text={c['options'][1]!r}"))
        a.bind(c,c['worker'],'F32')

    def test_quiet_and_pair(self):
        # Fixture for parser and join only. Not a measured F37 hit.
        alt=deepcopy(self.f)
        c=alt['rows'][1]['clauses'][4]
        calls=a.worker(self.log.replace('stop=no-onset chunks=3 total=462.7',
                                        'stop=quiet-first-400 chunks=2 total=302.7',1))
        c['worker'][0]=next(w for w in calls if w['reason']=='quiet-first-400')
        c['tts_ms']-=160
        with self.assertRaises(ValueError): a.bind(c,c['worker'],'F32')
        a.bind(c,c['worker'],'F37')
        p=a.compare(self.f,alt)[1]
        self.assertTrue(p['strict'])
        self.assertAlmostEqual(p['quiet_matches'][0]['worker_first_attempt_delta_ms'],-160)
        alt['rows'][1]['pcm_sha256']='wrong'
        self.assertFalse(a.compare(self.f,alt)[1]['strict'])
        alt['rows'][1]['input_sha256']='wrong'
        with self.assertRaises(ValueError): a.compare(self.f,alt)


if __name__=='__main__': unittest.main()
