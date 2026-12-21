"""Offline positive and negative regressions. No file writes or inference."""
from copy import deepcopy
import unittest
from unittest.mock import patch
import transfer as t


class Check(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v,cls.diff=t.variants()
        cls.idx,cls.sources,_=t.verified_sources({'gwBdev02',t.FB+'Off',t.FB+'On'})
        cls.build=t.build()
        cls.obs,cls.off=t.fb_arm(t.RUNS/(t.FB+'Off'),False,cls.build,cls.idx)

    def test_frozen_texts(self):
        for edge in ('Z23→CapP','CapP→C11','Z23→C11'):
            for scope in ('dev','holdout'):
                self.assertTrue(all(not x for x in self.diff[edge][scope].values()))
        self.assertEqual(self.diff['CapP→C11']['counterexamples']['primary'],['multiply','compare'])
        self.assertEqual(len(self.diff['T23→Z23']['holdout']['candidates']),16)

    def test_bad_arm(self):
        folder=t.RUNS/'fitCap06'
        inv=dict(t.read(folder/'invocation.json'),arm='C11')
        old=t.read
        with patch.object(t,'read',side_effect=lambda p:inv if p.name=='invocation.json' else old(p)):
            with self.assertRaises(ValueError):
                t.identity(folder,self.v,'voice')

    def test_tamper(self):
        folder=t.RUNS/'fitCap06'
        hashes=t.read(folder/'sha.json')
        hashes[str(t.pair.NX/'apps/Cap'/t.WK)]='0'*64
        old=t.read
        with patch.object(t,'read',side_effect=lambda p:hashes if p.name=='sha.json' else old(p)):
            with self.assertRaisesRegex(ValueError,'指纹'):
                t.identity(folder,self.v,'voice')

    def test_order_attempt_and_flag(self):
        g=self.obs[1]['rows'][0]['gateway']
        for bad in (dict(g,candidates=g['candidates'][::-1]),dict(g,attempts=0),dict(g,onset_retry_v1=True),dict(g,tts_text='不符')):
            with self.assertRaises(ValueError):
                t.check_gateway(bad,g['candidates'])

    def test_actual_off(self):
        self.assertEqual(self.off['metrics']['n'],24)
        self.assertEqual(self.off['metrics']['strict'],24)
        self.assertEqual(self.off['metrics']['retries'],4)
        self.assertEqual(self.off['changes'],{})
        self.assertEqual(len(self.obs[1]['rows']),24)

    def test_unaligned_logs(self):
        text=(t.RUNS/(t.FB+'Off')/'tts.log').read_text()
        with self.assertRaises(ValueError):
            t.sequence(text.replace('prefill code=','prefill =',1),self.obs[1]['rows'])
        with self.assertRaises(ValueError):
            t.sequence(text.replace('知道了。','出错。',1),self.obs[1]['rows'])

    def test_native_attempt_marker_fixture(self):
        rows=[dict(key='test',gateway=dict(attempts=2,candidates=['测试。'],onset_retry_v1=True),prefill_codes=[468,99])]
        log='''[qwen3-tts] prefill code=439
[q3tts] listening on 127.0.0.1:18404
[qwen3-tts] prefill code=468
[q3tts] gateway stop=no-onset chunks=3
[q3tts] onset_retry_v1 same_text=1
[tts-onset] original=468 next=99 margin=0.04
[qwen3-tts] prefill code=99
[q3tts] text='测试。' chunks=1 complete=True'''
        self.assertEqual(t.sequence(log,rows),{'test':99})
        for bad in [log.replace('next=99','next=98'),log.replace('same_text=1','same_text=0'),log.replace('no-onset','stall')]:
            with self.assertRaises(ValueError):
                t.sequence(bad,rows)

    def test_pair_logic_only(self):
        # Dry run against an in-memory duplicate, never report this as an On observation.
        arms={'Off':self.off,'On':deepcopy(self.off)}
        obs={'Off':self.obs,'On':deepcopy(self.obs)}
        cmp=t.fb_pair(arms,obs,self.sources)
        self.assertEqual(len(cmp['paired']['same']),24)
        self.assertEqual(cmp['paired']['strict']['raw_sustained_ms']['delta']['p50'],0)
        self.assertIn('24 对 PCM 相同','\n'.join(t.fb_text(dict(arms=arms,compare=cmp))))
        obs['On'][0]['TTS_RETRY_ABORT_MS']='900'
        with self.assertRaises(ValueError):
            t.fb_pair(arms,obs,self.sources)

    def test_verified_pair_quality_fixture(self):
        # Identical input here only exercises aggregation with authenticated records.
        # This never authorizes cross-run readback in fb_arm.
        arms={s:deepcopy(self.off) for s in ('Off','On')}
        original=t.pt.base.inspect(t.RUNS/'gwBdev02','dev',self.idx,[])[0]
        self.assertTrue(t.transcript(original))
        for arm in arms.values():
            row=arm['report']['rows'][0]
            self.assertEqual(row['sha256'],original['sha256'])
            for field in ('rb_status','rb_source','literal_score','spoken_score','heard'):
                row[field]=original[field]
        obs={'Off':self.obs,'On':deepcopy(self.obs)}
        cmp=t.fb_pair(arms,obs,self.sources)
        self.assertIn('ack',cmp['rb_keys'])
        self.assertEqual(cmp['cer_change'],0)
        self.assertIn('合并字符错误率差值','\n'.join(t.fb_text(dict(arms=arms,compare=cmp))))

    def test_missing_on(self):
        data=dict(arms={'Off':self.off},pending=['On'])
        self.assertIn('On 待测','\n'.join(t.fb_text(data)))

    def test_readback_corruption(self):
        idx=deepcopy(self.idx)
        item=idx[('gwBdev02','ack_0')][0][1]
        item['chunks'][0]['asr_input_sha256']='0'*64
        row=t.pt.base.inspect(t.RUNS/'gwBdev02','dev',idx,[])[0]
        self.assertEqual(row['rb_status'],'mismatch')
        self.assertFalse(t.transcript(row))

    def test_partial_runs_and_zero_ten(self):
        a=t.archival(t.RUNS/'gwHold06Z23','gwhold',self.v,{})
        self.assertFalse(a['complete'])
        self.assertEqual(a['metrics']['n'],40)
        b=t.archival(t.RUNS/'hold08B','direct',self.v,{})['metrics']
        self.assertEqual((b['zero'],b['ten'],b['short']),(6,2,8))

    def test_shared_voices(self):
        a={k:t.archival(t.RUNS/k,'voice',self.v,{}) for k in ['fitCap06','fitC11v13']}
        shared=t.shared_voice(a)
        self.assertEqual(len(shared['rows']),4)
        self.assertTrue(all(r['reusable'] and r['same_clauses'] for r in shared['rows']))
        self.assertEqual(sum(r['score']['edits'] for r in shared['rows']),1)
        self.assertEqual(sum(r['score']['ref_chars'] for r in shared['rows']),79)
        self.assertFalse(any(r['CapP']['voice_ms']==r['C11']['voice_ms'] for r in shared['rows']))


if __name__=='__main__':
    unittest.main(verbosity=2)
