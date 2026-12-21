"""In-memory negative checks and real FB2Trial07 regressions. No models or writes."""
from copy import deepcopy
from unittest.mock import patch
import unittest
import review as v

t=v.t


class Review(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d=v.collect();cls.rows=cls.d['rows'];cls.stats=cls.d['stats'];cls.meta=t.build();cls.raw={};cls.arms={}
        for s in v.SIDES:cls.raw[s],cls.arms[s]=v.arm(s,cls.meta,{})
        cls.log=(t.RUNS/v.NAMES['On']/'tts.log').read_text()

    def test_primary_pair(self):
        self.assertTrue(self.d['comparison_match'])
        self.assertEqual(len(self.rows),24)
        self.assertEqual(self.stats['all']['Off']['strict'],24)
        self.assertEqual(self.stats['all']['On']['strict'],23)
        self.assertEqual([p['final_frame_differences'] for p in self.rows.values() if p['ack']],[14,14,6,15])
        self.assertTrue(all(p['primary_frame_equal'] and p['same']['codes'] for p in self.rows.values()))

    def test_original_comparison_tamper(self):
        orig=t.read(v.CMP);orig['on']['tail_cut']=[]
        with self.assertRaisesRegex(ValueError,'重建'):v.reconcile(self.raw,self.arms,self.meta,orig)

    def test_no_silent_success(self):
        x=self.rows['polyphone']['On'];self.assertFalse(x['strict']);self.assertFalse(x['gateway']['failed'])
        self.assertEqual((x['audio_ms'],x['active10_ms'],x['active5_ms'],x['hits5_ms']),(205,10,10,[0,20]))
        self.assertIsNone(x['raw_sustained_ms']);self.assertIsNone(x['attempts'][-1]['complete'])
        self.assertEqual(x['attempts'][-1]['terminal'],'stall');self.assertIsNone(x['confirm4_ms'])

    def test_worker_errors(self):
        rows=self.raw['On'][1]['rows']
        for log in [self.log.replace('same_text=1','same_text=0',1),self.log.replace('next=439','next=448',1),
                    self.log.replace('stop=no-onset','stop=stall',1),self.log.replace('stop=stall','stop=no-onset',1),
                    self.log.replace('frame0 codes: [468','frame0 codes: [439'),self.log.replace('complete=True','complete=False')]:
            with self.assertRaises(ValueError):v.events(log,rows)

    def test_timing_not_zero_imputed(self):
        self.assertEqual(self.stats['trigger']['delta']['raw_sustained_ms']['n'],3)
        self.assertEqual(self.stats['trigger']['delta']['first_ms']['n'],4)
        self.assertAlmostEqual(self.stats['trigger']['delta']['raw_sustained_ms']['mean'],107.831373,places=5)
        self.assertAlmostEqual(self.stats['strict']['Off']['rtf'],.82212936,places=6)
        self.assertAlmostEqual(self.stats['strict']['On']['rtf'],.82635342,places=6)
        self.assertIsNone(v.timing([None])['p50']);self.assertEqual(v.timing([None,-1,3,5])['p95'],5)

    def test_untouched_drift(self):
        self.assertEqual(sum(not p['ack'] and not p['drift'] for p in self.rows.values()),20)
        for field,bad in [('packet_samples',[1]),('sha256','x')]:
            arms=deepcopy(self.arms);arms['On']['rows']['ack'][field]=bad
            self.assertTrue(v.pairs(arms)['ack']['drift'])
        arms=deepcopy(self.arms);arms['On']['rows']['ack']['attempts'][0]['frame0'][1]+=1
        self.assertTrue(v.pairs(arms)['ack']['drift'])

    @staticmethod
    def fake_readback():
        # Fixture uses actual samples only to exercise matching and 16 kHz resampling.
        name=v.NAMES['On'];run='runs/'+name;tag='polyphone_0';key='polyphone';text=t.pt.base.clause_eval.dev[key]
        pcm=(t.RUNS/name/'pcm'/(tag+'.pcm')).read_bytes();samples=v.np.frombuffer(pcm,dtype='<i2');data=t.pt.base.decoder.resample(samples)
        chunk=dict(text='测',start_sample=0,end_sample=len(samples),asr_input_sha256=v.audit.digest(data),samples_16k=len(data)//2,stopped_reason='eos')
        item=dict(kind='tts',run=run,tag=tag,file=run+'/pcm/'+tag+'.pcm',group=key,round=0,status='ok',chunks=[chunk],ref=text,heard='测',pcm_sha256=v.audit.digest(pcm))
        return {(name,tag):[('fixture#1',item)]}

    def test_asr_identity(self):
        idx=self.fake_readback();key=next(iter(idx));targets=['runs/'+name for name in v.NAMES.values()]
        v.check_index(idx,targets)
        for update in [dict(run=targets[0]),dict(group='ack'),dict(file='wrong.pcm'),dict(chunks=[{}])]:
            bad=deepcopy(idx);bad[key][0][1].update(update)
            with self.assertRaises(ValueError):v.check_index(bad,targets)
        with self.assertRaises(ValueError):v.check_index({key:idx[key]*2},targets)

    def test_asr_pcm_and_chunk_tamper(self):
        idx=self.fake_readback();key=next(iter(idx));_,arm=v.arm('On',self.meta,idx)
        self.assertEqual(arm['rows']['polyphone']['asr']['heard'],'测')
        self.assertFalse(arm['rows']['polyphone']['strict'])
        bad=deepcopy(idx);bad[key][0][1]['chunks'][0]['stopped_reason']='limit'
        self.assertIsNone(v.arm('On',self.meta,bad)[1]['rows']['polyphone']['asr'])
        bad=deepcopy(idx);bad[key][0][1]['pcm_sha256']='0'*64
        with self.assertRaises(ValueError):v.arm('On',self.meta,bad)
        bad=deepcopy(idx);bad[key][0][1]['chunks'][0]['asr_input_sha256']='0'*64
        with self.assertRaises(ValueError):v.arm('On',self.meta,bad)

    def test_partial_asr_and_failure_membership(self):
        sample=deepcopy(self.rows['polyphone']);sample['Off']['asr']=dict(ref_chars=11,edits=0);sample['On']['asr']=None
        self.assertEqual(v.quality({'polyphone':sample})['n'],0)
        sample['On']['asr']=dict(ref_chars=11,edits=10)
        q=v.quality({'polyphone':sample});self.assertEqual(q['n'],1);self.assertAlmostEqual(q['On']['cer'],10/11)
        self.assertFalse(sample['strict_both'])

    def test_without_backfill(self):
        with patch.object(v,'readbacks',return_value=({},dict(state='待回收'))):
            report=v.collect();self.assertEqual(report['stats']['all']['quality']['n'],0)
            self.assertIn('待回收',v.render(report));self.assertIn('0/24',v.render(report))


if __name__=='__main__':unittest.main(verbosity=2)
