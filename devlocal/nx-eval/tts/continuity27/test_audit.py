"""Regression and rejection tests on read-only paired archives."""
from copy import deepcopy
import sys
from pathlib import Path
import unittest
import wave

sys.path.insert(0,str(Path(__file__).resolve().parent))
import audit as a


class Audit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report=a.generate(a.RB_SOURCES)
        cls.b,cls.c=cls.report['base'],cls.report['candidate']
        cls.B,cls.C=[{r['id']:r for r in x['rows']}for x in (cls.b,cls.c)]
        cls.folder=a.RUNS/a.BATCH_C
        cls.raw=a.records(cls.folder/'voice.jsonl')[1]
        with wave.open(str(cls.folder/(cls.raw['tag']+'.wav')),'rb') as f:
            cls.pcm=f.readframes(f.getnframes())

    def test_pairs(self):
        self.assertTrue(self.report['complete'])
        p=self.report['pairs']
        self.assertEqual(len(p),25)
        self.assertEqual([sum(v[key] for v in p.values()) for key in ['same_asr','same_reply','same_pcm','clean_turn']], [24,4,1,24])
        self.assertFalse(p['w_30s']['clean_turn'])
        aligned=[c for v in p.values() for c in v['same_order_text']]
        self.assertEqual((len(aligned),sum(c['same_pcm']for c in aligned)),(19,13))
        for arm in (self.b,self.c):
            self.assertEqual((arm['summary']['unique_input'],arm['summary']['unique_pcm']),(24,21))
            self.assertTrue(all(r['text_equal'] for r in arm['rows']))
            self.assertEqual(arm['logs'],'matched')
        self.assertEqual([x['summary']['readbacks'] for x in [self.b,self.c]],[24,7])

    def test_counts(self):
        for arm,expected in [(self.b,(196,13,14,3,0,0,0,2)),(self.c,(154,16,30,1,1,1,1,0))]:
            self.assertEqual(tuple(arm['summary'][k] for k in ['clauses','retry_clauses','extra','tail','failed','empty','zero','short']),expected)

    def test_failed_terminal_retained(self):
        r=self.C['w01_greet']
        c=r['clauses'][-1]
        self.assertEqual((c['order'],c['text'],c['error'],c['attempts']),(5,'//github.com/OpenBMB/','no_speech_onset',5))
        self.assertTrue(c['failed'])
        self.assertEqual(c['start_sample'],c['end_sample'])
        self.assertEqual((c['first_packet'],c['active_ms'],c['max_gap_ms']),(None,0,0))
        self.assertEqual([x['kind']for x in c['log']],['retry']*4+['FAILED'])
        self.assertAlmostEqual(r['final_minus_playout_ms'],430.96,places=2)
        self.assertTrue(all(g['clause']<4 for g in r['timing']['gaps']))
        self.assertEqual(r['readback']['status'],'missing')

    def test_identical_text_different_pcm(self):
        l,r=[arm['n04_q_pause350']['clauses'][1] for arm in (self.B,self.C)]
        self.assertEqual(l['text'],r['text'])
        self.assertNotEqual(l['pcm_sha256'],r['pcm_sha256'])
        self.assertEqual((l['active_ms'],l['audio_ms'],l['rb_ops']),(1670,1990,'='*11))
        self.assertEqual((r['active_ms'],r['audio_ms'],r['failed'],r['tail_cut'],r['attempts']),(710,960,False,True,2))
        self.assertNotIn('rb_ops',r)
        self.assertNotIn('deletions',r)
        self.assertEqual(self.C['n04_q_pause350']['history_status'],'user_with_audio_notice')

    def test_short_and_deletions(self):
        for k in ['w06_long_input','p04_long_pause600']:
            c=self.B[k]['clauses'][4]
            self.assertEqual((c['text'],c['audio_ms'],c['active_ms'],c['deletions']),('首先，',10,10,['首先']))
            self.assertTrue(c['tail_cut'])
            self.assertNotIn('无活动',c['flags'])
        self.assertEqual(self.B['w05_cpu_gpu']['clauses'][11]['deletions'],['它擅长并行处理大量数据'])

    def test_windows_and_thresholds(self):
        self.assertEqual(a.acoustic(bytes(240))['active_ms'],0)
        self.assertEqual(a.acoustic(bytes(240)+b'\x00\x20'*120+bytes(239))['active_ms'],5)
        src=dict(text='四个汉字',attempts=1,internal_quiet_ms=0,tail_cut=False,failed=False)
        self.assertEqual(a.classify(dict(src,active_ms=280)),[])
        self.assertEqual(a.classify(dict(src,active_ms=275)),['每汉字活动过短'])
        self.assertEqual(a.classify(dict(src,text='汉',active_ms=100)),[])

    def test_strict_readback(self):
        row=deepcopy(self.B['n04_q_pause350'])
        sha=row['pcm_sha256']
        src=a.rb_index(['rbB25'])[0][sha][0][2]
        for field,val in [('ref','other'),('clause_text','other'),('expected_bytes',1),('status','error'),('pcm_sha256','x'),('excluded',['barge']),('chunks',[]),('chunks',[None]),('heard','different')]:
            self.assertEqual(a.readback(row,{sha:[('fake',1,dict(src,**{field:val}))]})['status'],'excluded_or_mismatch')
        for field,val in [('start_sample',1),('end_sample',1),('stopped_reason','timeout')]:
            obj=deepcopy(src)
            obj['chunks'][0][field]=val
            self.assertEqual(a.readback(row,{sha:[('fake',1,obj)]})['status'],'excluded_or_mismatch')
        other=deepcopy(src)
        other['chunks'][0]['text']='多'+other['chunks'][0]['text']
        other['heard']='多'+other['heard']
        self.assertEqual(a.readback(row,{sha:[('fake',1,src),('fake',2,other)]})['status'],'ambiguous')
        self.assertEqual(a.readback(row,{})['status'],'missing')

    def test_continuity(self):
        for arm,total,long in [(self.b,15978.74,10),(self.c,9309.45,6)]:
            s=arm['summary']
            self.assertAlmostEqual(sum(s[k] for k in ('first_ms','later_ms','within_ms')),total)
            self.assertAlmostEqual(s['underrun_ms'],total)
            self.assertEqual((s['gt500'],s['pcm_quiet_gt500']),(long,0))
        l,r=[self.C[k]for k in ('q_f09','p01_qf09_pause660')]
        self.assertEqual(l['pcm_sha256'],r['pcm_sha256'])
        for row,val in [(l,1974.71),(r,1982.66)]:
            c=row['clauses'][1]
            self.assertEqual((c['attempts'],len(c['log'])),(4,3))
            self.assertAlmostEqual(c['max_gap_ms'],val)

    def test_reject_bad_packets_and_events(self):
        for key,val,reason in [('clause_idx',1,'clause_order'),('sample_rate',16000,'clause_order'),('audio_ms',1,'packet_boundary'),('epoch',0,'clause_order'),('speech_ms',-1,'active_disagreement'),('attempts',0,'completion')]:
            raw=deepcopy(self.raw)
            next(e for t,e in raw['events'] if e['type']=='tts_clause')[key]=val
            with self.assertRaisesRegex(ValueError,reason):
                a.split(raw,self.pcm)
        with self.assertRaisesRegex(ValueError,'pcm_size'):
            a.split(self.raw,self.pcm[:-2])
        raw=deepcopy(self.raw)
        raw['metrics']['tts_failed_clauses']=0
        with self.assertRaisesRegex(ValueError,'tts_failed_clauses'):
            a.split(raw,self.pcm)
        raw['events']=[p for p in raw['events'] if p[1].get('clause_idx')!=4]
        with self.assertRaisesRegex(ValueError,'clause_count'):
            a.split(raw,self.pcm)

    def test_reject_final_and_input(self):
        for key,val,reason in [('final_ms',0,'final_order'),('reply','x','final_identity'),('sha256','fake','input_identity')]:
            with self.assertRaisesRegex(ValueError,reason):
                a.inspect(self.folder,dict(self.raw,**{key:val}),2,{})
        raw=deepcopy(self.raw)
        raw['events'][-1][1]['state']='speaking'
        with self.assertRaisesRegex(ValueError,'final_idle'):
            a.inspect(self.folder,raw,2,{})

    def test_reject_missing_and_bad_logs(self):
        missing=a.batch('not_an_archive','C11',{})
        self.assertFalse(missing['complete'])
        self.assertTrue(missing['errors'])
        self.assertEqual(a.pair(self.b,missing),{})
        fake=deepcopy(self.c['rows'])
        fake[1]['clauses'][-1]['attempts']-=1
        self.assertEqual(a.logs(self.folder,fake),'event_order_mismatch')
        fake[1]['input_sha256']='wrong'
        self.assertNotIn('w01_greet',a.pair(self.b,{'rows':fake}))
        self.assertEqual(a.logs(self.folder,fake[:-1]),'connection_count_mismatch')
        with self.assertRaisesRegex(ValueError,'unsafe'):
            a.path(a.HERE,'../outside.json')


if __name__=='__main__':
    unittest.main(verbosity=2)
