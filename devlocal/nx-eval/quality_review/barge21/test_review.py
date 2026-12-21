import unittest
from pathlib import Path
import review as r


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results=r.collect(r.DEFAULT+['B=refB-recovery','D=diagV-barge'])
        cls.c=cls.results['C11']
        cls.s=cls.c['voice']
        cls.l=cls.c['recovery']

    def test_denominator(self):
        self.assertEqual(self.s['stats']['planned'],10)
        self.assertEqual(self.s['stats']['correct'],9)
        self.assertEqual(self.s['stats']['false_cuts'],[r.ir.NOISE[0]])
        self.assertEqual(self.s['stats']['positive_cuts'],4)
        self.assertAlmostEqual(self.s['stats']['positive_p50_ms'],495.833,places=3)
        self.assertEqual(self.l['stats']['correct'],8)
        self.assertEqual(len(self.c['paired']),4)
        self.assertTrue(all(x['same_story_prefix'] and x['same_pcm_by_horizon'] and x['same_delta_by_horizon'] for x in self.c['paired'].values()))
        self.assertTrue(all(x['stale']==0 and x['old_delta']==0 and x['old_final']==0 for x in self.s['rows'].values() if x['cut']))

    def test_cancel(self):
        self.assertEqual(self.s['manifest'],self.l['manifest'])
        self.assertEqual((self.s['phase_samples'],self.l['phase_samples']),(70,198))
        self.assertEqual(self.s['rows']['p_cancel']['asr'],'算了，不用讲了。')
        self.assertEqual(self.l['rows']['p_cancel']['asr'],'不用讲了。')
        p=self.c['paired']['p_cancel']
        self.assertAlmostEqual(p['delta_cut_ms'],753.092,places=3)
        self.assertEqual(p['buffer_short_minus_recovery_ms'],752)
        self.assertTrue(p['same_trigger'])
        self.assertEqual(self.s['diagnostics']+self.l['diagnostics'],[])

    def test_censored(self):
        key='p_switch_weather'
        short,long=self.s['rows'][key],self.l['rows'][key]
        self.assertIsNone(short['final'])
        self.assertEqual(short['text'],long['final'])
        p=self.c['paired'][key]
        self.assertEqual(p['horizon_ms'],5035)
        self.assertFalse(p['recovery_final_by_horizon'])
        self.assertEqual(p['recovery_pcm_by_horizon']['duration_ms'],1035)
        self.assertEqual(long['successor']['duration_ms'],6015)
        self.assertGreater(long['final_ms'],p['horizon_ms'])
        noise=self.s['rows'][r.ir.NOISE[0]]
        self.assertIsNone(noise['final'])
        self.assertEqual(noise['successor']['duration_ms'],1575)
        self.assertIn('年迈的父亲',noise['asr'])

    def test_earlier_batches(self):
        self.assertEqual(self.results['B']['recovery']['stats']['correct'],5)
        self.assertTrue(self.results['D']['voice']['diagnostics'])
        out=r.report(self.results)
        self.assertIn('短窗打断同协议逐例比较',out)
        self.assertIn('同连接恢复同协议逐例比较',out)
        self.assertEqual(out,r.report(self.results))

    def test_pair_guards(self):
        x=self.s['rows']['p_cancel']
        y=self.l['rows']['p_cancel']
        with self.assertRaises(ValueError): r.pair(x,dict(y,injection='bad'),[],[])
        with self.assertRaises(ValueError): r.pair(x,dict(y,id='p_stop'),[],[])
        with self.assertRaises(ValueError): r.collect(['B=../refB-recovery'])
        with self.assertRaises(ValueError): r.collect(['C=warm16C-barge','C=refB-recovery'])
        with self.assertRaises(ValueError): r.collect(['B=refB-recovery']*2)
        with self.assertRaises(ValueError): r.collect(['B=absent-archive-for-unittest-barge'])

    def test_log_abstention(self):
        lines=['WebSocket /ws/voice [accepted]','[gw] turn_end lag=0.2ms trigger=foo speech=2.32s']
        self.assertEqual(r.align_logs(lines,[['foo']],Path('log'))[0][0]['frames'],145)
        for expected in [[['foo'],['foo']],[['bar']],[[]]]:
            self.assertIsNone(r.align_logs(lines,expected,Path('log')))
        self.assertEqual(r.frame_count('1.57'),98)
        self.assertIsNone(r.frame_count('1.56'))

    def test_window_is_inclusive_and_epoch_specific(self):
        pcm=[(2,3,b'yy'),(3,4,b'aa'),(3,5,b'bb')]
        self.assertEqual(r.snapshot(pcm,3,4)['sha256'],r.ir.sha(b'aa'))
        self.assertIsNone(r.snapshot(pcm,3,3.99)['sha256'])
        self.assertEqual(r.snapshot(pcm,3,5)['sha256'],r.ir.sha(b'aabb'))


if __name__=='__main__':
    unittest.main()
