"""Local regression tests. No network or model needed."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

import review as q
z=q.z


class Recorded(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index=q.readbacks(['rbMandarin'])
        cls.j=asyncio.run(q.review(cls.index));cls.rows=cls.j['rows']

    def test_all_inputs(self):
        self.assertEqual((len(self.rows),len({r['text'] for r in self.rows.values()})),(68,59))
        for name,counts in [('langT23',(18,1,5,21,3)),('phraseT23',(15,2,7,21,3)),('numbersT23',(19,0,1,19,1))]:
            s=self.j['summary'][name]
            self.assertEqual(tuple(s['direct'].get(k,0) for k in ('emitted','tail_cut','failed'))+
                             tuple(s['z'].get(k,0) for k in ('emitted','unknown')),counts)
        self.assertEqual(self.j['summary']['langT23']['readback'],{'ok':24})
        for group in ('phraseT23','numbersT23'):
            self.assertEqual(self.j['summary'][group]['readback'],{'missing':q.SOURCES[group]})

    def test_known_retries(self):
        for key in ('first','retry','story'):
            r=self.rows['phraseT23/'+key];alt=self.rows['phraseT23/'+key+'_alt']
            self.assertEqual(r['literal']['status'],'failed')
            self.assertEqual(r['z']['attempt_sources'],[r['id'],alt['id']])
            self.assertEqual(r['z']['pcm_sha256'],alt['literal']['pcm_sha256'])
        for key in ('rhetorical','compute','name_stop'):
            r=self.rows['phraseT23/'+key]
            self.assertEqual((r['z']['status'],r['z']['attempts_observed']),('emitted',1))
            self.assertNotEqual(r['z']['tts_text'],r['text'])
        self.assertTrue(all(g['split_all_emitted'] for g in self.j['groups'] if g['split']))

    def test_never_skip_missing(self):
        quote=self.rows['langT23/quotation']['z']
        self.assertEqual((quote['status'],quote['attempts_observed']),('unknown',0))
        groups={g['baseline']:g for g in self.j['groups']}
        for k,paired in [('fruit','failed'),('polyphone','emitted')]:
            self.assertFalse(groups[k]['in_z'])
            self.assertEqual(groups[k]['z'],'unknown')
            self.assertEqual(groups[k]['paired_retry']['status'],paired)
        row=self.rows['phraseT23/fruit_pause']['z']
        self.assertEqual(row['attempts_observed'],1)
        self.assertEqual(row['missing'],row['order'][1])
        self.assertIn(self.rows['phraseT23/fruit']['text'],row['order'][2:])

    def test_grace(self):
        self.assertEqual([k for k,v in self.rows.items() if v['z']!=v['grace']],['phraseT23/first','numbersT23/ratio_spoken'])
        f=self.rows['phraseT23/first'];r=self.rows['numbersT23/ratio_spoken']
        self.assertEqual(f['z']['pcm_sha256'],f['grace']['pcm_sha256'])
        self.assertAlmostEqual(f['grace']['voice_ms']-f['z']['voice_ms'],159.34,places=2)
        self.assertEqual((r['source_active_ms'],r['source_lead_ms'],r['source_complete']),(1390,50,True))
        self.assertEqual(r['first_strong_windows_ms'],[55,705,710,715,720])
        self.assertEqual(r['earliest_confirmation_ms'],725)
        self.assertEqual((r['z']['status'],r['grace']['status']),('unknown','emitted'))
        self.assertAlmostEqual(r['grace']['sustained_ms'],836.62,places=2)
        self.assertFalse(r['grace']['same_pcm_as_source'])

    def test_noise_false_positive(self):
        for arm,late in [('z',[]),('grace',['late_clicks'])]:
            false=[k for k,p in self.j['controls'].items() if p[arm]['attempts_observed']==1]
            self.assertEqual(false,['four_clicks','loud_noise']+late)
            for k in false:self.assertEqual(self.j['controls'][k][arm]['status'],'tail_cut')
            for k in ['silence','weak_only','pulse','pulse_in_hiss','real_10ms_plus_quiet']:
                r=self.j['controls'][k][arm]
                self.assertEqual(r['pcm_sha256'],q.sha(z.tone(160,.05,600)))
        self.assertEqual(self.j['controls']['silence']['z'],self.j['controls']['silence']['grace'])

    def test_source_readback_cannot_certify_emission(self):
        for key in ('retry','story','polyphone','rhetorical'):
            r=self.rows['langT23/'+key]
            self.assertEqual((r['readback']['heard'],r['literal']['status']),('嗯。','failed'))
        self.assertEqual(self.rows['langT23/fruit']['readback']['score']['edits'],0)
        self.assertEqual(self.rows['langT23/fruit']['z']['status'],'unknown')
        r=self.rows['langT23/ack'];pcm=(q.run_path('langT23')/'pcm/ack_0.pcm').read_bytes()
        key=('langT23','ack_0')
        def check(index):return q.reading(index,'langT23','ack',r['text'],r['reference'],pcm)['status']
        self.assertEqual(check({key:self.index[key]*2}),'ambiguous')
        for field,value,expected in [('stopped_reason','limit','mismatch'),('asr_input_sha256','bad','asr_input_mismatch'),('end_sample',1,'mismatch')]:
            idx=deepcopy(self.index);idx[key][0][1]['chunks'][0][field]=value
            self.assertEqual(check(idx),expected)

    def test_silence_after_commit_never_retries(self):
        primary=z.attempt(z.tone(80)+bytes(1300*48));alt=z.attempt(z.tone(200))
        for mode in (False,True):
            for attempt in (primary,(*alt[:3],b'Q1NO')):
                result=asyncio.run(q.exercise('测试。',{'测试。':('a',attempt),'测试！':('b',alt)},grace=mode))
                self.assertEqual((result['status'],result['attempt_sources']),('tail_cut',['a']))


class GatewayData(unittest.TestCase):
    def sample(self,pcm,tries=2,**kw):
        texts=['测试。','测试！']
        meta=dict(attempts=tries,candidates=texts,tts_text=texts[tries-1],failed=False,tail_cut=False);meta.update(kw)
        return dict(round=0,metadata=True,gateway=meta,sha256=q.sha(pcm),samples=len(pcm)//2,
            total_ms=500,arrivals_ms=[450] if pcm else [],packet_samples=[len(pcm)//2] if pcm else [],active_ms=len(pcm)//48)

    def test_outcome_classification(self):
        data=z.tone(200)
        for pcm,attrs,status,ok in [(data,{},'emitted',True),(data,{'tail_cut':True},'tail_cut',False),
                        (b'',{'failed':True},'failed',False),(b'',{},'no_pcm',False),(z.tone(10),{},'short',False),
                        (data,{'failed':True},'inconsistent',False),(data,{'transport_error':'EOF'},'transport',False)]:
            item=q.measured_row(self.sample(pcm,**attrs),pcm)
            self.assertEqual((item['status'],item['recovered']),(status,ok))
        legacy=self.sample(data);legacy.update(metadata=False,gateway={})
        self.assertIsNone(q.measured_row(legacy,data)['recovered'])
        for patch in [dict(sha256='no'),dict(active_ms=0),dict(arrivals_ms=[600])]:
            r=self.sample(data);r.update(patch)
            with self.assertRaises(ValueError):q.measured_row(r,data)
        with self.assertRaises(ValueError):q.measured_row(self.sample(data,tts_text='错。'),data)

    def test_gateway_all_planned_rows_kept(self):
        with tempfile.TemporaryDirectory(dir=q.HERE) as path:
            root=Path(path);(root/'pcm').mkdir();texts,refs=q.clause_plan('dev');rows=[]
            for key,pcm,attrs in [('ack',b'',dict(failed=True)),('story',z.tone(200),{}),('retry',z.tone(200),dict(tail_cut=True)),
                                  ('fruit',z.tone(200),{})]:
                row=dict(self.sample(pcm,**attrs),key=key);rows.append(row)
                (root/'pcm'/(key+'_0.pcm')).write_bytes(pcm)
            rows.append(rows[-1])
            (root/'references.json').write_text(json.dumps(refs))
            (root/'results.json').write_text(json.dumps(dict(scope='gateway_clause',mode='dev',rounds=1,texts=texts,rows=rows)))
            summary=q.measured(root,{})
            self.assertEqual(summary['planned'],24)
            self.assertEqual(summary['counts'],dict(missing=20,duplicate=1,failed=1,tail_cut=1,emitted=1))
            self.assertEqual(summary['readback']['no_pcm'],1)
            self.assertEqual(summary['recovered'],['story'])
            self.assertEqual(summary['known_attempts'],3)


if __name__=='__main__':unittest.main()
