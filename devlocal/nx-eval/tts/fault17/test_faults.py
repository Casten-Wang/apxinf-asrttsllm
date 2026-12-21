"""Local archive regression tests. Synthetic records are never written into reports."""
from copy import deepcopy
import unittest
from unittest.mock import patch
import audit_faults as a

t=a.t


class Faults(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc=a.collect()
        cls.names=cls.doc['core']
        cls.runs=cls.doc['runs']
        cls.b=cls.runs[cls.names['B']]['rows']
        cls.g=cls.runs[cls.names['gw']]['rows']
        cls.raw=(t.RUNS/cls.names['B']/'tts.log').read_text()
        cls.head='[q3tts] listening on 127.0.0.1:18404\n[qwen3-tts] prefill code=468\n[qwen3-tts] frame0 codes: '+str([468]+[5]*15)+'\n'

    def test_nine_actual(self):
        for arm in ('B','A','T23'):
            r=self.runs[self.names[arm]]
            self.assertEqual(r['terminals'],{'ok':39,'no_eos':9})
            self.assertEqual([k for k,x in r['rows'].items() if a.primary(x)['complete'] is False],self.doc['faults'])
            self.assertEqual(r['first_code_counts']['439']['no_eos'],2)
            self.assertEqual(r['first_code_counts']['956']['ok'],6)
            self.assertEqual(sum(y['frame'] for y in self.doc['compare'][self.names[arm]].values()),48)
        self.assertEqual(sum(y['pcm'] for y in self.doc['compare'][self.names['T23']].values()),2)

    def test_no_eos_wall_clock(self):
        x=self.b['h_story01'];p=a.primary(x)
        self.assertEqual((p['frames'],p['warn']['wall_s'],x['audio_ms']),(240,15.38,19200))
        for bad in [dict(p,wall_ms=19200),dict(p,warn=dict(p['warn'],budget_s=19.2))]:
            with self.assertRaises(ValueError):a.bind(bad,x['text'])

    def test_worker_alignment(self):
        x=self.b['h_story01'];p=a.primary(x)
        with self.assertRaises(ValueError):a.bind(p,'错误')
        with self.assertRaises(ValueError):a.bind(p,x['text'],dict(packet_samples=[1],samples=x['samples']))
        with self.assertRaises(ValueError):a.parse_worker(self.raw+self.head)
        with self.assertRaises(ValueError):a.parse_worker(self.head.replace('code=468','code=439')+'[q3tts] gateway stop=stall chunks=2 total=120.1ms')
        with self.assertRaises(ValueError):a.parse_worker(self.head)
        with self.assertRaises(ValueError):a.parse_worker(self.raw.replace('complete=False','complete=True'))

    def test_pipe_not_no_eos(self):
        self.assertEqual(self.runs[self.names['gw']]['terminals'],{'ok':45,'pipe':15})
        attempts=[p for row in self.g.values() for p in row['attempts'] if p['terminal']=='pipe']
        self.assertTrue(all(p['complete'] is None and p['mapping']=='order' for p in attempts))

    def test_active_and_short(self):
        for k in ('h_entity01','h_neg04'):
            x=self.b[k];y=self.g[k]
            self.assertEqual((x['active5_ms'],x['active10_ms'],x['confirm4_ms']),(5,10,None))
            self.assertEqual((y['audio_ms'],y['active5_ms'],y['active10_ms']),(5,5,0))
            self.assertEqual(x['replay']['cut_at_ms'],1205)
        self.assertEqual(self.b['h_pause03']['confirm4_ms'],455)
        self.assertEqual(self.b['h_pause03']['replay']['cut_at_ms'],3355)
        self.assertEqual(self.b['h_pause03']['tail5_ms'],14965)

    def test_late_controls(self):
        self.assertEqual([self.b[k]['lead10_ms'] for k in self.doc['controls']],[2090,1320])
        self.assertEqual([self.b[k]['replay']['decision'] for k in self.doc['controls']],['retry','retry'])

    def test_all_primary_replay(self):
        sims=[x['replay'] for x in self.b.values()]
        self.assertEqual(sum(s['same_decision'] for s in sims),48)
        self.assertEqual(sum(s['same_pcm'] is True for s in sims),40)
        self.assertEqual(sum(s['same_pcm'] is None for s in sims),8)

    def test_boundary(self):
        for pre,post,expected in [(179,239,'pass'),(180,0,'retry'),(0,240,'tail')]:
            x=bytes(240*pre)+b'\x00\x40'*120+bytes(240*post)
            got=a.replay_b(x,a.pcm_windows(x))
            self.assertEqual(got['decision'],expected)
            if expected=='pass':self.assertEqual(got['duration_ms'],215)
        with self.assertRaises(ValueError):a.pcm_windows(bytes(239))
        with self.assertRaises(ValueError):a.acoustic(bytes(240),self.b['h_story01'])

    def test_gateway_stop_fixture(self):
        for reason in ('no-onset','stall'):
            stop=a.parse_worker(self.head+f'[q3tts] gateway stop={reason} chunks=3 total=24.9ms')[0]
            self.assertIsNone(stop['complete']);self.assertEqual(stop['terminal'],reason)

    def test_refuse_mismatched_gateway(self):
        g=self.g['h_story01']['gateway']
        for bad in (dict(g,attempts=0),dict(g,tts_text='意外'),dict(g,candidates=g['candidates'][::-1])):
            with self.assertRaises(ValueError):t.check_gateway(bad,g['candidates'])

    def test_readback_fixture_pcm_and_resampling(self):
        # A fixture exercises authenticated identity and validation only. No ASR is run.
        x=self.b['h_pause03'];name=self.names['B'];key='h_pause03';tag=x['tag']
        pcm=a.np.fromfile(t.RUNS/name/'pcm'/(tag+'.pcm'),dtype='<i2');raw=t.pt.base.decoder.resample(pcm)
        row=dict(run=name,key=key,text=x['text'],spoken=x['text'],tag=tag,round=0,samples=len(pcm),sha256=x['sha256'],valid=True,silent=False,flags=[])
        part=dict(text='测试',start_sample=0,end_sample=len(pcm),asr_input_sha256=a.digest(raw),samples_16k=len(raw)//2,stopped_reason='eos')
        item=dict(status='ok',run='runs/'+name,tag=tag,ref=x['text'],pcm_sha256=x['sha256'],round=0,group=key,heard='测试',chunks=[part])
        src={'fixture':dict(health=self.runs[name]['health'])}
        def test(update):
            idx={(name,tag):[('fixture#1',update)]};copy=deepcopy(row);t.pt.base.attach(copy,idx,pcm)
            return a.readback(copy,idx,src)
        self.assertEqual(test(item)['heard'],'测试')
        self.assertIsNone(test(dict(item,run='runs/wrong')))
        self.assertIsNone(test(dict(item,pcm_sha256='0'*64)))
        self.assertIsNone(test(dict(item,chunks=[dict(part,asr_input_sha256='0'*64)])))
        self.assertIsNone(test(dict(item,chunks=[dict(part,stopped_reason='max_tokens')])))
        self.assertIsNone(test(dict(item,tag='wrong')))

    def test_future_table_fixture(self):
        d=deepcopy(self.doc);r=d['runs'];r['fixtureCapP']=dict(r[self.names['gw']],arm='CapP')
        d['compare']['fixtureCapP']=d['compare'][self.names['gw']]
        txt=a.render(d);self.assertIn('新增对照 fixtureCapP',txt);self.assertNotIn('CapP 缺完整',txt)
        d['runs']={name:q for name,q in r.items() if q['arm']!='C11'}
        self.assertIn('C11 缺完整',a.render(d))

    def test_hard_fail_extra_attempt(self):
        v,_=t.variants();blocks=a.parse_worker(self.raw)
        with patch.object(a,'parse_worker',return_value=blocks+[blocks[-1]]):
            with self.assertRaisesRegex(ValueError,'额外'):
                a.archive(t.RUNS/self.names['B'],'direct',v,{}, {})


if __name__=='__main__':
    unittest.main(verbosity=2)
