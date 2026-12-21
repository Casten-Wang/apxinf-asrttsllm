"""Offline tests for assess.py. Uses in-memory fixtures and optional local devB."""
import copy
import csv
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np

import assess as a


def fixture(key,group='base',eos=False,increment=0,speaker=None):
    return dict(group=group,id=key,tag='tag_'+key,sha256=a.sha(key.encode()),ref='一二三。',
                speaker=speaker,eos=eos,voice_ms=110+increment,pcm_ms=100+increment,
                asr=['一二三'],replies=1,reply='好的',metrics={'asr_ms':42},
                timeline=[[100+increment,1,2400]],events=[[50,dict(type='asr_final',text='一二三')],
                                                        [60,dict(type='llm_delta',delta='好')]])


def fake_read(name,rows,catalog=None,tails=None):
    if catalog is None:
        catalog={r['id']:r for r in rows}
    def audit(root):
        for r in rows:
            if r.get('multi_epoch') or r['group']=='interrupt' or r.get('voice_ms') is None:
                continue
            w=dict.fromkeys(a.WEB,0)
            w.update(web_voice_ms=r['voice_ms']+20,web_sustained_ms=r['voice_ms']+30,
                     web_underrun_ms=10,web_last_ms=r['voice_ms']+120)
            yield dict(tag=r['tag'],id=r['id'],pcm_sha256='mock_pcm',**w)
    with patch.object(Path,'read_text',return_value='\n'.join(map(json.dumps,rows))),patch.object(a.playout,'audit',audit):
        return a.read_run(name,Path(name),catalog,tails or {})


def match(left,right):
    return list(a.pairs(fake_read('A',left),fake_read('B',right)))


class Analysis(unittest.TestCase):
    def test_tail_alignment(self):
        raw=fixture('a')
        for sha,tail,status in [(raw['sha256'],55.5,'ok'),('wrong',50,'hash_mismatch'),(raw['sha256'],None,'unavailable')]:
            r=fake_read('A',[raw],tails={'a':dict(sha=sha,tail_ms=tail)})[0]
            self.assertEqual(r['tail_status'],status)
            self.assertEqual(r.get('speech_to_web_ms'),185.5 if status=='ok' else None)
            self.assertEqual(r.get('speech_to_voice_ms'),165.5 if status=='ok' else None)
            self.assertEqual(r['asr_to_delta_ms'],10)
            self.assertEqual(r['delta_to_pcm_ms'],40)
            self.assertEqual(r['web_underrun_fraction'],.1)
        self.assertEqual(fake_read('A',[raw])[0]['tail_status'],'missing')

    def test_eos_duplicates_hash_and_failures(self):
        x=fixture('a')
        dup=dict(x,tag='repeat')
        self.assertEqual(match([x,dup],[x])[0]['excluded'],['baseline_duplicate'])
        eos=match([x],[dict(x,eos=True)])
        self.assertEqual(len(eos),2)
        self.assertFalse(any(p['eligible'] for p in eos))
        self.assertIn('input_mismatch',match([x],[dict(x,sha256='bad')])[0]['excluded'])
        self.assertFalse(match([x],[dict(x,compromised=True)])[0]['eligible'])
        self.assertFalse(match([x],[dict(x,multi_epoch=True)])[0]['eligible'])
        self.assertFalse(match([x],[dict(x,early=True)])[0]['eligible'])
        self.assertFalse(match([x],[dict(x,history=['different'])])[0]['eligible'])
        self.assertFalse(match([x],[dict(x,reply='')])[0]['eligible'])
        self.assertFalse(match([x],[dict(x,asr=[])])[0]['eligible'])

    def test_multiturn_prefix_and_prior_replies(self):
        raw=[fixture(f's1_t0{i}','s1',speaker='same') for i in range(1,4)]
        other=copy.deepcopy(raw)
        other[1]['reply']='修改后的回复'
        pairs=match(raw,other)
        self.assertTrue(pairs[1]['eligible'])
        self.assertFalse(pairs[2]['eligible'])
        self.assertFalse(pairs[2]['matched'])
        self.assertNotIn('delta_voice_ms',pairs[2])
        self.assertIn('history_mismatch',pairs[2]['excluded'])
        self.assertEqual(a.comparison(pairs,10,3)['metrics']['voice_ms']['bootstrap']['skip'],'context')
        catalog={r['id']:r for r in raw}
        orphan=fake_read('A',[raw[-1]],catalog)[0]
        self.assertIn('unverified_history',orphan['failures'])
        self.assertFalse(orphan['performance'])
        raw[0]['error']='timeout'
        self.assertFalse(fake_read('A',raw)[2]['performance'])

    def test_eligibility_denominators(self):
        rows=fake_read('A',[fixture('x'),dict(fixture('y'),asr=[]),dict(fixture('z'),early=True)])
        s=a.summary(rows)
        self.assertEqual((s['n'],s['failure_rows'],s['performance_n']),(3,2,1))
        self.assertEqual(s['asr_all']['cer'],1/3)
        self.assertEqual(s['asr_performance']['exact_rate'],1)
        self.assertEqual(s['metrics']['speech_to_web_ms']['n'],0)

    def test_pair_differences_and_metric_missingness(self):
        def arm(name,values):
            raw=[fixture(str(i),increment=v) for i,v in enumerate(values)]
            return fake_read(name,raw,tails={'0':dict(sha=raw[0]['sha256'],tail_ms=42)})
        p=list(a.pairs(arm('A',[0,100,120]),arm('B',[40,180,60])))
        self.assertEqual([x['delta_web_voice_ms'] for x in p],[40,80,-60])
        m=a.comparison(p,22,3)['metrics']
        self.assertEqual(m['web_voice_ms']['delta']['p50'],40)
        self.assertEqual(m['web_voice_ms']['p50_diff'],-40)
        self.assertEqual(m['web_voice_ms']['bootstrap']['skip'],'no_speaker_labels')
        self.assertEqual(m['speech_to_web_ms']['delta']['n'],1)

    def test_bootstrap_preserves_unequal_speaker_clusters(self):
        x=[(0,10),(100,115),(50,100),(60,55),(70,50)]
        labels=['a','a','a','b','c']
        rows=[dict(speaker=s,context=False,a_x=b,b_x=c) for s,(b,c) in zip(labels,x)]
        result=a.bootstrap(rows,'x',257,777)
        self.assertEqual(result,a.bootstrap(rows[::-1],'x',257,777))
        data=np.array(x)
        samples=[]
        for draw in np.random.default_rng(777).integers(3,size=(257,3)):
            idx=[i for j in draw for i,s in enumerate(labels) if s=='abc'[j]]
            b,c=data[idx].T
            samples.append((np.median(c)-np.median(b),np.median(c-b)))
        expected=np.percentile(samples,[2.5,97.5],axis=0)
        np.testing.assert_allclose(result['delta_p50_ci95'],expected[:,1])
        np.testing.assert_allclose(result['p50_diff_ci95'],expected[:,0])
        self.assertEqual(a.bootstrap(rows[:2],'x',4,0)['skip'],'too_few_speakers')
        self.assertEqual(a.bootstrap(rows,'x',0,0)['skip'],'disabled')

    def test_missing_wav_isolated(self):
        raw=[fixture('x'),fixture('y')]
        def calculate(_,r,delay=20):
            if r['id']=='x':
                raise FileNotFoundError('test')
            return dict(web_voice_ms=r['voice_ms']+delay,web_all_stall_ms=0)
        rows=[dict(tag=r['tag'],id=r['id'],group='base',interrupt=False,multi_epoch=False,voice_ms=110,stall_ms=0) for r in raw]
        with patch.object(a.playout,'audit',side_effect=FileNotFoundError()),patch.object(a.playout,'calculate',calculate):
            a.web_rows(Path('A'),rows,raw)
        self.assertIn('web_error',rows[0])
        self.assertEqual(rows[1]['web_voice_ms'],130)

    def test_names_and_repeated_directories(self):
        self.assertEqual(a.named_run('new=path/to/run'),('new',Path('path/to/run')))
        self.assertEqual(a.named_run('path/to/run'),('run',Path('path/to/run')))
        for paths in [[('A',Path('x')),('A',Path('y'))],[('A',Path('x')),('B',Path('./x'))]]:
            with self.assertRaises(ValueError):
                a.analyze(paths,Path('unused'))

    @unittest.skipUnless((a.ROOT/'runs/devB/voice.jsonl').is_file(),'local devB unavailable')
    def test_devB_replay_and_memory_exports(self):
        report,rows,_=a.analyze([('B',a.ROOT/'runs/devB')],a.ROOT/'catalog.json')
        s=report['runs']['B']['measured']
        self.assertEqual((s['n'],s['performance_n'],s['asr_all']['chars']),(8,8,96))
        self.assertAlmostEqual(s['metrics']['web_voice_ms']['p50'],839.07)
        self.assertEqual((s['stall_over_300_n'],s['quiet_over_300_n']),(2,5))
        self.assertEqual(report['runs']['B']['interrupt']['interrupt']['false_cuts'],2)
        duplicate=copy.deepcopy(rows)
        for r in duplicate:
            r['run']='synthetic'
        paired=list(a.pairs(rows,duplicate))
        report['pairs']['synthetic']={g:a.comparison(v,10,3) for g,v in a.groups(paired).items()}
        json.dumps(report,allow_nan=False)
        self.assertEqual(report['pairs']['synthetic']['measured']['performance_n'],8)
        for name,table in a.tables(report,rows,paired):
            with self.subTest(table=name):
                fields=list(dict.fromkeys(k for row in table for k in row))
                buf=io.StringIO()
                with patch.object(Path,'open') as fake:
                    fake.return_value.__enter__.return_value=buf
                    a.score.save_csv(Path('memory'),table,fields)
                buf.seek(0)
                self.assertEqual(len(list(csv.DictReader(buf))),len(table))


if __name__=='__main__':
    unittest.main()
