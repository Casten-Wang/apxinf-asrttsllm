"""Run as its own process to preserve the two original readback import conventions."""
from copy import deepcopy
import json
import unittest
import latency as q


class Timing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data=q.evaluate();cls.arms=cls.data['arms']
        cls.raw=json.loads((q.ROOT/'runs/fitZ23/voice.jsonl').read_text().splitlines()[0])

    def test_traces(self):
        self.assertEqual([len(a['rows']) for a in self.arms.values()],[14,4])
        for p in self.data['paired'].values():
            self.assertTrue(p['input_sha']);self.assertFalse(p['reply']);self.assertFalse(p['wav_sha'])
        self.assertEqual(self.data['control']['exact_pcm'],10)
        for arm in self.arms.values():
            for row in arm['rows'].values():
                for name,c in row['candidates'].items():
                    self.assertEqual(c['metrics']['pcm_sha256'],row['baseline']['pcm_sha256'])
                    self.assertAlmostEqual(c['delta']['web_voice_ms'],int(name.split('-')[1]) if name.startswith('delay') else 0)

    def test_real_retry_and_cuts(self):
        a=self.arms['devMK'];z=self.arms['fitZ23']
        self.assertAlmostEqual(a['rows']['w02_sky']['clauses'][0]['no_onset_cost_ms'],1342.1)
        self.assertAlmostEqual(a['summary']['gaps']['after_cut'],1346.17)
        self.assertEqual(z['rows']['w03_fruits']['clauses'][0]['no_onset_cost_ms'],461)
        self.assertTrue(all(row['prebuffer_ms']<1 for row in z['rows'].values()))
        self.assertAlmostEqual(z['summary']['total_ms'],187.71)
        self.assertAlmostEqual(a['summary']['total_ms'],3107.26)

    def test_slowdown_reversal(self):
        for a in self.arms.values():
            s=a['summary'];self.assertGreater(s['models']['overlap-200-2']['total_ms'],s['total_ms'])
            self.assertLess(s['models']['overlap-200-1']['total_ms'],s['total_ms'])
        self.assertEqual(self.arms['fitZ23']['summary']['models']['delay-160']['total_ms'],0)

    def test_clock_model(self):
        r=self.raw;n=q.clause_bounds(r)[1][0];orig=r['timeline']
        for f in (1,1.25,2,2.5):
            moved,model=q.overlap(r,320,f);p=moved['timeline'];u=model['useful_overlap_ms']
            self.assertEqual(p[:2],orig[:2]);self.assertAlmostEqual(p[n+1][0]-orig[n+1][0],(f-2)*u)
            self.assertGreaterEqual(p[n][0],orig[n][0]);self.assertEqual([a[1:] for a in p],[a[1:] for a in orig])
        self.assertIsNone(q.overlap(r,10000,1)[1])
        with self.assertRaises(ValueError):q.overlap(r,200,.5)

    def test_reject_corruption(self):
        for field,value in [(0,0),(1,99),(2,113),(2,118)]:
            r=deepcopy(self.raw);r['timeline'][1][field]=value
            with self.assertRaises(ValueError):q.clause_bounds(r)
        r=deepcopy(self.raw);r['timeline'][0][2]+=2;r['timeline'][-1][2]-=2
        with self.assertRaises(ValueError):q.clause_bounds(r)
        r=deepcopy(self.raw);r['compromised']=True
        with self.assertRaises(ValueError):q.clause_bounds(r)


if __name__=='__main__':unittest.main()
