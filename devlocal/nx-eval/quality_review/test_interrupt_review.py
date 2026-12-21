"""Archived-run regressions with in-memory fault injection. No board or network."""
import copy
import json
import unittest
from unittest.mock import patch

from quality_review import interrupt_review as audit


class InterruptReview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = audit.build(audit.DEFAULT, 'interrupt_archive')
        cls.groups = {g['run']: g for g in cls.report['groups']}

    def row(self, label, key):
        folder = audit.ROOT/'runs'/label
        kind = self.groups[label]['protocol']
        records = (folder/(kind+'.jsonl')).read_text().splitlines()
        return next(r for r in map(json.loads,records) if r.get('id',r.get('case'))==key)

    def probe(self, label, r):
        d = dict(id=r['id'],invalid=[])
        audit.interrupt(r,audit.ROOT/'runs'/label,self.groups[label]['protocol'],d)
        return d

    def wire(self, r):
        d = dict(id=r['case'],invalid=[])
        audit.wire(r,d)
        return d

    def test_reference_coverage_and_original_aggregates(self):
        self.assertEqual(sum(g['summary']['valid'] for g in self.groups.values()),48)
        for label,g in self.groups.items():
            self.assertTrue(g['verified'] and g['gateway_match'])
            self.assertEqual(g['missing'],[])
            self.assertFalse(g['summary']['invalid'])
            if g['protocol']=='voice':
                self.assertEqual(g['summary']['new_final'],1)
                self.assertEqual(g['summary']['new_pcm'],5)
                self.assertEqual(g['summary']['noise'],[1,2])
                self.assertEqual(g['summary']['positive'],[4,4])
                continue
            archived = audit.load(audit.ROOT/'runs'/label/(g['protocol']+'_summary.json'))
            self.assertEqual(g['summary']['raw_pass'],archived['passed'])
            self.assertEqual(g['summary'].get('passed',g['summary']['correct']),archived['passed'])
            self.assertEqual(g['summary'].get('follow_ok'),archived.get('follow_ok'))
        self.assertEqual(self.groups['refB-wire']['summary']['packets'],97)
        self.assertEqual(self.groups['refB-recovery']['summary']['backchannel'],[3,3])
        self.assertAlmostEqual(self.groups['refB-recovery']['summary']['follow_ms']['p50'],714.31147,places=4)

    def test_corrupt_text_in_successor_not_late_story(self):
        g = self.groups['refB-recovery']
        self.assertEqual(g['summary']['stale_delta'],0)
        self.assertEqual(g['summary']['stale'],0)
        self.assertEqual([x['id'] for x in g['rows'] if x.get('new_delta_replacement') and
                          x['new_clause_replacement'] and x['replacement_char']],['p_stop','p_wrong_wait','b_en','b_dui'])

    def test_protocol_and_input_exclusions(self):
        a = self.groups['devJS']
        b = copy.deepcopy(self.groups['devJS23'])
        p = audit.pair(a,b)
        self.assertEqual((p['n'],p['gain'],p['loss'],p['delta_ms']['n']),(9,0,0,4))
        self.assertEqual(p['rows'][-1]['excluded'],'dynamic')
        b['rows'][0]['source']='changed'
        self.assertEqual(audit.pair(a,b)['n'],8)
        b['verified']=False
        self.assertEqual(audit.pair(a,b)['n'],0)
        with self.assertRaises(ValueError):
            audit.pair(a,self.groups['refB-recovery'])

    def test_invalid_injection_not_counted_in_follow(self):
        r = self.row('refB-recovery','p_stop')
        r['input_hashes']['injection']='bad'
        d = self.probe('refB-recovery',r)
        self.assertIn('injection_hash',d['invalid'])
        self.assertIn('injection_wav',d['invalid'])
        s = audit.summarize([d],'recovery')
        self.assertEqual((s['total'],s['raw_follow'],s['valid'],s['follow_ms']['n']),(1,1,0,0))

    def test_missing_follow_is_failure_not_lost_cut(self):
        r = self.row('refB-recovery','p_cancel')
        r['events'] = [e for e in r['events'] if e['order']<=r['follow_order']]
        s = audit.summarize([self.probe('refB-recovery',r)],'recovery')
        self.assertEqual((s['valid'],s['cuts'],s['attempts'],s['follow_ok'],s['passed']),(1,1,1,0,0))

    def test_late_packet_recomputed_even_when_counter_is_zero(self):
        r = self.row('devJS','p_stop')
        r['timeline'].append([r['timeline'][-1][0]+1,1,512])
        d = self.probe('devJS',r)
        self.assertEqual(d['stale'],1)
        self.assertTrue(d['stale_disagreement'])

    def test_short_no_cut_window_and_unverified_active_status(self):
        r = self.row('devJS','b_en')
        r['events'] = [[t,e] for t,e in r['events'] if e['type']!='llm_final']
        self.assertIn('incomplete_no_cut_window',self.probe('devJS',r)['invalid'])
        r['active_at_inject'] = False
        self.assertIn('inactive',self.probe('devJS',r)['invalid'])

    def test_duplicate_rows_and_missing_keys(self):
        folder = audit.ROOT/'runs'/'devJS'
        one = json.dumps(self.row('devJS','b_en'))
        original = audit.Path.read_text
        def duplicate(path,*args,**kwargs):
            return one+'\n'+one if path==folder/'voice.jsonl' else original(path,*args,**kwargs)
        with patch.object(audit.Path,'read_text',duplicate):
            g = audit.review(folder,'voice')
        self.assertEqual((g['summary']['total'],g['summary']['valid'],len(g['missing'])),(2,0,9))
        self.assertEqual([r['invalid'] for r in g['rows']],[['duplicate'],['duplicate']])

    def test_inflight_distinct_from_post_ack(self):
        r = self.row('refB-wire','reset_active')
        ev = r['events']
        i = next(i for i,e in enumerate(ev) if e['type']=='barge_in')
        packet = next(e for e in ev if e['type']=='pcm')
        ev.insert(i,dict(packet,ms=ev[i]['ms']-.1))
        r.update(audio_packets=2, in_flight_packets=1)
        d = self.wire(r)
        self.assertEqual((d['inflight'],d['stale'],d['post_ack'],d['correct']),(1,0,0,True))
        ev.append(dict(packet,ms=r['ack_ms']+5,leak=True))
        r.update(audio_packets=3,leak_packets=1,stale_after_ack=1)
        d = self.wire(r)
        self.assertEqual((d['inflight'],d['stale'],d['post_ack'],d['correct']),(1,1,1,False))

    def test_silence_and_explicit_trigger(self):
        r = self.row('refB-wire','silence')
        r['elapsed_ms'] -= 1000
        self.assertIn('short_window',self.wire(r)['invalid'])
        r = self.row('refB-wire','odd')
        next(e for e in r['events'] if e['type']=='asr_final')['trigger']='vad'
        d = self.wire(r)
        self.assertFalse(d['accepted'])
        self.assertTrue(d['asr_exact'])


if __name__=='__main__':
    unittest.main()
