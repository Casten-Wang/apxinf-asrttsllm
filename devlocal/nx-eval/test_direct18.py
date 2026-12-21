"""Check the direct TTS report against the archived PCM and injected readback faults."""
import copy, unittest
import numpy as np
import direct18 as d

class DirectEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root=d.P('reports/direct18ABC')
        cls.result=d.load(cls.root/'details.json')
        cls.rows=cls.result['groups']['B']['rows']

    def test_archive(self):
        for path,expected in d.load(self.root/'checksums.json').items():
            self.assertEqual(d.sha(d.P(path)),expected,path)
        for arm,group in self.result['groups'].items():
            # The in-memory gap intervals are tuples. Compare their wire representation.
            encoded=d.json.dumps(d.collect(arm,{},set()), allow_nan=False)
            self.assertEqual(d.json.loads(encoded),{k:group[k] for k in ['library','model','voice','rows','health']})

    def test_percentiles(self):
        self.assertEqual(d.dist([]),[None,None]); self.assertEqual(d.dist(range(1,21)),[10.5,19])

    def test_impulses_and_late(self):
        impulse=[r for r in self.rows if 0<r['active5_ms']<30]
        self.assertEqual(len(impulse),2)
        self.assertTrue(all(not r['eligible'] and r['web_sustained_ms'] is None for r in impulse))
        for key in ('h_num02','h_short03'):
            row,=[r for r in self.rows if r['key']==key]
            self.assertTrue(row['web_sustained_ms']>640 and row['eligible'])

    def test_silence(self):
        silent=[r for r in self.rows if r['silent']]
        self.assertEqual(len(silent),6)
        s=d.summary(silent);self.assertEqual(s['spoken']['full_cer'],1)
        self.assertEqual(s['onset'],[None,None]); self.assertIsNone(s['rtf'])
        self.assertTrue(all(r['score_basis']=='silent_deletion' for r in silent))
        self.assertIsNone(d.summary(self.rows)['literal']['full_cer'])

    def test_pairs(self):
        groups=self.result['groups']
        for key,stats in self.result['pairs'].items():
            a,b=key.split(' → ');left,right=(groups[k]['rows'] for k in (a,b))
            self.assertEqual([x['spoken'] for x in left],[x['spoken'] for x in right])
            dl={x['key']:x['web_sustained_ms'] for x in left if x['eligible']}
            dr={x['key']:x['web_sustained_ms'] for x in right if x['eligible']}
            self.assertEqual(stats['n'],len(dl.keys() & dr.keys()))
            self.assertEqual(stats['web_sustained_ms'],d.dist(dr[k]-dl[k] for k in dl.keys() & dr.keys()))

    def test_readback(self):
        row=next(r for r in self.rows if r['eligible']);x=np.fromfile(row['pcm'],dtype='<i2');raw=d.a.decoder.resample(x)
        chunk=dict(start_sample=0,end_sample=len(x),text=row['text'],stopped_reason='eos',asr_input_sha256=d.hashlib.sha256(raw).hexdigest(),samples_16k=len(raw)//2)
        item=dict(status='ok',ref=row['text'],pcm_sha256=row['sha256'],group=row['key'],round=0,heard=row['text'],chunks=[chunk])
        for change,expect in [({},'ok'),({'pcm_sha256':'x'},'mismatch'),({'chunks':[dict(chunk,stopped_reason='limit')]},'non_eos'),({'chunks':[dict(chunk,asr_input_sha256='bad')]},'mismatch'),({'chunks':[dict(chunk,end_sample=len(x)-1)]},'mismatch'),({'status':'error'},'error')]:
            with self.subTest(expect=expect):
                r=copy.deepcopy(row);d.a.attach(r,{(r['run'],r['tag']):[('fixture',dict(item,**change))]},x)
                self.assertEqual(r['rb_status'],expect)
                self.assertEqual(d.summary([r])['literal']['full_cer'],0 if expect=='ok' else None)

if __name__=='__main__': unittest.main()
