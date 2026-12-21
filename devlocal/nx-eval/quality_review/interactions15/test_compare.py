"""Local archive regressions. No data is written to runs/."""
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import unquote, urlsplit

from quality_review.interactions15 import compare as audit


FOLDERS = {'voice':'devJ', 'wire':'refB-wire', 'recovery':'refB-recovery'}


def folder(kind):
    return audit.ROOT/'runs'/FOLDERS[kind]


def get(kind,key):
    source=folder(kind)/(kind+'.jsonl')
    return next(r for r in map(json.loads,source.read_text().splitlines()) if r.get('case',r.get('id'))==key)


def assess(kind,r):
    return audit.check(r,folder(kind),kind,r.get('case',r.get('id')),1,{})


class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc=audit.build(audit.DEFAULT)
        cls.versions=cls.doc['versions']
        cls.md=audit.render(cls.doc,'archive')

    def test_plans_and_incomplete_batch(self):
        rows=0
        for parts in self.versions.values():
            for kind,p in parts.items():
                s=p['summary']
                self.assertEqual(s['planned'], len(audit.ir.EXPECTED[kind]))
                self.assertEqual(sum(s['states'].values()), s['planned'])
                rows+=s['observed_rows']
        self.assertEqual(rows,61)
        d=self.versions['D']['voice']['summary']
        self.assertEqual((d['states']['通过'],d['states']['失败'],d['states']['缺行']),(2,1,7))
        self.assertEqual(d['noise'],dict(planned=2,valid=0,cuts=0))
        self.assertIn('|B|短窗打断|0|—/10|',self.md)

    def test_short_window_truncation(self):
        for v in ('J','JS','JS23','V'):
            s=self.versions[v]['voice']['summary']
            self.assertEqual((s['positive']['cuts'],s['backchannel']['cuts'],s['noise']['cuts'],s['echo']['cuts']),(4,0,1,0))
            self.assertEqual((s['states']['通过'],s['cuts'],s['successor_final'],s['stale_packets']),(9,5,1,0))
        self.assertIn('vad_cut 29 帧 × 5',self.md)
        self.assertIn('|0/5/5/5|',self.md)

    def test_follow_success_does_not_erase_false_cuts(self):
        p=self.versions['B']['recovery']
        s=p['summary']
        self.assertEqual((s['states']['通过'],s['follow_ok'],s['response_ok'],s['attempts']),(5,8,8,8))
        self.assertEqual((s['cuts'],s['stale_packets'],s['stale_delta'],s['stale_final']),(7,0,0,0))
        for key in audit.ir.BACK:
            slot=p['slots'][key]
            self.assertEqual(slot['state'],'失败')
            self.assertIn('false_cut',slot['rows'][0]['problems'])
            self.assertTrue(slot['rows'][0]['follow_verified'])
        self.assertIn('停止或纠正后仍提猫',p['slots']['p_stop']['rows'][0]['review'])

    def test_wire_packets_and_ack(self):
        p=self.versions['B']['wire']
        s=p['summary']
        self.assertEqual((s['states']['通过'],s['spoken'],s['accepted'],s['pcm'],s['leak']),(10,9,9,97,0))
        for key,kind in zip(audit.RESETS,['state','barge_in']):
            r=p['slots'][key]['rows'][0]
            self.assertEqual((r['ack_kind'],r['idle'],r['post_ack'],r['stale']),(kind,True,0,0))

    def test_source_links(self):
        links=re.findall(r'\]\(([^)]+)\)',self.md)
        self.assertGreater(len(links),200)
        for link in links:
            u=urlsplit(link)
            self.assertEqual(u.scheme,'file')
            path=Path(unquote(u.path))
            self.assertTrue(path.is_file(),link)
            if u.fragment:
                line=int(u.fragment[1:])
                self.assertTrue(0<line<=len(path.read_bytes().splitlines()),link)
        for parts in self.versions.values():
            for kind,part in parts.items():
                for key,slot in part['slots'].items():
                    for r in slot['rows']:
                        self.assertEqual(links.count(r['evidence']),2)
                        self.assertRegex(r['source'],r'^[0-9a-f]{64}$')
                        src=Path(unquote(urlsplit(r['evidence']).path))
                        raw=json.loads(src.read_bytes().splitlines()[r['line']-1])
                        self.assertEqual(raw.get('case',raw.get('id')),key)

    def test_deterministic(self):
        again=audit.build(audit.DEFAULT)
        self.assertEqual(self.md,audit.render(again,'archive'))
        self.assertEqual(json.dumps(self.doc,allow_nan=False),json.dumps(again,allow_nan=False))

    def test_exact_future_names_and_absence(self):
        with TemporaryDirectory(dir=audit.HERE) as root:
            root=Path(root)
            specs=['C=runs/warm14C-barge','C=runs/matchC13-recovery','C=runs/matchC13-wire','D=empty-wire']
            parts=audit.build(specs,runs=root)['versions']
            for k,n in [('voice',10),('recovery',8),('wire',10)]:
                self.assertEqual(parts['C'][k]['summary']['states']['缺文件'],n)
                if k!='wire': self.assertEqual(parts['D'][k]['summary']['states']['未提供'],n)
            self.assertEqual(audit.parse('runs/warm14C-barge',root),('warm14C-barge',root/'warm14C-barge','voice'))
            for bad in [['X=../bad-wire'],['bad/name=ok-wire'],['X=*.jsonl'],['X=ok-wire','Y=runs/ok-wire']]:
                with self.assertRaises(ValueError): audit.build(bad,runs=root)

    def test_duplicate_corrupt_and_non_target(self):
        with TemporaryDirectory(dir=audit.HERE) as root:
            root=Path(root)
            sub=root/'new-barge'
            sub.mkdir()
            item=json.dumps(get('voice','b_en'))
            lines=['','{','{"group":"ordinary"}',item,'{"id":"extra","group":"interrupt"}',item,
                   '{"id":"b_en"}','{"x":NaN}','{"group":"interrupt","id":"p_stop","error":"failed"}']
            (sub/'voice.jsonl').write_text('\n'.join(lines))
            doc=audit.build(['new-barge'],runs=root)
            part=doc['versions']['new-barge']['voice']
            batch=part['batches'][0]
            self.assertEqual((batch['excluded'],len(batch['extra'])),(1,4))
            slot=part['slots']['b_en']
            self.assertEqual([r['line'] for r in slot['rows']],[4,6])
            self.assertEqual(slot['state'],'重复')
            s=part['summary']
            self.assertEqual((s['evaluable'],s['raw_failed'],s['states']['缺行'],s['states']['证据不足']),(0,1,8,1))
            self.assertIn('重复不计',audit.render(doc,'test'))
            json.dumps(doc,allow_nan=False)


class Faults(unittest.TestCase):
    def test_invalid_activity_hash_and_window(self):
        r=get('voice','b_en')
        r['events']=[[t,e] for t,e in r['events'] if e['type']!='llm_final']
        self.assertIn('incomplete_no_cut_window',assess('voice',r)['invalid'])
        r['active_at_inject']=False
        self.assertIn('inactive',assess('voice',r)['invalid'])
        r=get('recovery','p_cancel')
        r['input_hashes']['injection']='bad'
        self.assertEqual(assess('recovery',r)['state'],'证据不足')
        r=get('voice','p_stop')
        del r['cut_ms']
        self.assertIn('missing_cut_observation',assess('voice',r)['invalid'])

    def test_stale_pcm_counter_and_old_text(self):
        r=get('voice','p_stop')
        r['timeline'].append([r['timeline'][-1][0]+1,1,512])
        d=assess('voice',r)
        self.assertEqual(d['stale'],1)
        self.assertIn('stale_count',d['invalid'])
        r=get('voice','p_stop')
        r['events'].append([r['events'][-1][0]+1,dict(type='llm_delta',epoch=1,delta='旧')])
        d=assess('voice',r)
        self.assertEqual((d['old_delta_count'],d['stale'],d['state']),(1,0,'失败'))

    def test_follow_absent_or_wrong_weather(self):
        r=get('recovery','p_cancel')
        r['events']=[e for e in r['events'] if e['order']<=r['follow_order']]
        d=assess('recovery',r)
        self.assertEqual((d['cut'],d['follow_verified'],d['response_verified'],d['state']),(True,False,True,'失败'))
        r=get('recovery','p_cancel')
        r['input_hashes'][audit.ir.FOLLOW]='wrong'
        self.assertFalse(assess('recovery',r)['follow_verified'])
        r=get('recovery','p_cancel')
        r['follow']['reply']='unrelated'
        self.assertFalse(assess('recovery',r)['follow_verified'])

    def test_recompute_follow_gap_and_reset_activity(self):
        r=get('recovery','p_cancel')
        r['follow_start_ms']-=100
        d=assess('recovery',r)
        self.assertIn('follow_drain_or_epoch',d['problems'])
        self.assertFalse(d['follow_verified'])
        r=get('wire','reset_active')
        r['reset_ms']-=30
        self.assertIn('reset_before_activity',assess('wire',r)['invalid'])

    def test_response_manifest_and_tts_failure(self):
        r=get('recovery','p_cancel')
        r['files'][f"recovery_p_cancel_epoch{r['response']['epoch']}.wav"]='wrong'
        d=assess('recovery',r)
        self.assertTrue(d['media_errors'])
        self.assertEqual(d['state'],'证据不足')
        self.assertFalse(d['response_verified'])
        self.assertTrue(d['follow_verified'])
        r=get('voice','p_stop')
        r['events'].append([r['events'][-1][0]+1,dict(type='tts_clause',epoch=3,failed=True)])
        d=assess('voice',r)
        self.assertIn('downstream_error',d['problems'])
        self.assertTrue(d['cut'])

    def test_wire_eos_silence_and_no_ack(self):
        r=get('wire','odd')
        next(e for e in r['events'] if e['type']=='asr_final')['trigger']='vad'
        d=assess('wire',r)
        self.assertEqual((d['accepted'],d['asr_exact'],d['state']),(False,True,'失败'))
        r=get('wire','silence')
        r['elapsed_ms']-=1000
        self.assertIn('short_window',assess('wire',r)['invalid'])
        r=get('wire','reset_active')
        r['events']=[e for e in r['events'] if e['ms']<r['ack_ms']-1]
        d=assess('wire',r)
        self.assertIn('no_ack',d['invalid'])
        self.assertNotIn('stale',d)
        self.assertNotIn('inflight',d)

    def test_wire_confirmed_leak_vs_inflight(self):
        r=get('wire','reset_active')
        ev=r['events']
        i=next(i for i,e in enumerate(ev) if e['type']=='barge_in')
        p=next(e for e in ev if e['type']=='pcm')
        ev.insert(i,dict(p,ms=ev[i]['ms']-.1))
        r.update(audio_packets=2,in_flight_packets=1,audible_packets=2,audio_bytes=2*p['n'])
        d=assess('wire',r)
        self.assertEqual((d['inflight'],d['post_ack'],d['stale'],d['state']),(1,0,0,'通过'))
        ev.append(dict(p,ms=r['ack_ms']+5,leak=True))
        r.update(audio_packets=3,audible_packets=3,audio_bytes=3*p['n'],leak_packets=1,
                 leak_bytes=p['n'],leak_observed=True,stale_after_ack=1)
        d=assess('wire',r)
        self.assertEqual((d['inflight'],d['post_ack'],d['stale'],d['state']),(1,1,1,'失败'))


if __name__=='__main__': unittest.main()
