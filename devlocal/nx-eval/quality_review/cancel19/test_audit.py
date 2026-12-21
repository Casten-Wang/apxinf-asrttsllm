import json
import unittest
import numpy as np
import audit


class Timing(unittest.TestCase):
    def test_clip_and_ignore_fully_cancelled_nodes(self):
        # 25..45, 45..65 (unplayed), notification at 40. Rejected first packet stays in WAV.
        row = dict(inject_ms=30., cut_ms=10., story_epoch=1, cancelled_queue_ms=25.,
                   stages={'injection':{'start_ms':30.}}, timeline=[
                       dict(order=1, epoch=1, nbytes=960, accepted=False),
                       dict(order=2, epoch=1, nbytes=960, accepted=True, at_ms=5., begin_ms=25., end_ms=40.),
                       dict(order=3, epoch=1, nbytes=960, accepted=True, at_ms=6., begin_ms=45., end_ms=45.)])
        event = dict(order=4, at_ms=40., cancelled_queue_ms=25.)
        audio = np.repeat([0, 1000, 0], 480)
        m = audit.old_audio(row, audio, event, np.full(160, 1000))
        self.assertEqual((m['old_play_end_ms'], m['double_active_ms'], m['discarded_ms']), (10.,10,25.))
        event['cancelled_queue_ms']=5.
        with self.assertRaises(ValueError):
            audit.old_audio(row, audio, event, np.full(160, 1000))

    def test_energy_gaps_and_incomplete_window(self):
        self.assertEqual(audit.islands(np.array([0, 5, 11])), [[0,60],[110,120]])
        self.assertEqual(audit.islands(audit.hits(np.full(159,1000))), [])
        self.assertEqual(audit.islands(audit.hits(np.repeat([327,328],160))), [[10,20]])

    def test_p95(self):
        self.assertEqual(audit.stats([5,4,12,23]), dict(n=4,p50=8.5,p95=23))


class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b, cls.c = [{r['id']:r for r in audit.batch(label)['rows']} for label in ('B','C11')]
        cls.folder = audit.ROOT/'runs'/'matchC13-recovery'
        cls.record = audit.compare.read_batch(cls.folder,'recovery',{})['records'][0]

    def test_inputs_and_controls(self):
        self.assertEqual(len(self.b), 8)
        self.assertEqual(self.b.keys(),self.c.keys())
        self.assertEqual({k for k in self.b if self.b[k]['input_hashes']!=self.c[k]['input_hashes']},{'echo'})
        self.assertEqual({k for k,v in self.b.items() if not v['structural_pass']},{'b_en','b_dui','b_haode'})
        self.assertTrue(all(v['structural_pass'] and v['cut']==v['positive'] for v in self.c.values()))
        self.assertTrue(all(v['response_kind']=='original_story' and v['stale_pcm'] is None for v in self.c.values() if not v['cut']))

    def test_drained_and_second_burst(self):
        r = self.c['p_cancel']
        self.assertEqual(r['energy_ms'],[[20,500],[820,1560]])
        self.assertAlmostEqual(r['island_start_to_notice_ms'][1],484.366,places=3)
        self.assertEqual(r['discarded_ms'], 0)
        self.assertAlmostEqual(r['drained_before_notice_ms'],333.769,places=3)
        self.assertEqual((r['old_last_active_end_ms'],r['old_active_ms'],r['double_active_ms']),(950,890,560))
        self.assertLess(self.c['p_wrong_wait']['island_start_to_notice_ms'][1],0)

    def test_successor_and_stale(self):
        for rows in [self.b,self.c]:
            for r in rows.values():
                if r['cut']:
                    self.assertEqual((r['stale_pcm'],r['stale_delta'],r['stale_final']),(0,0,0))
                self.assertTrue(r['follow']['delta_matches'] and r['response']['delta_matches'])
                self.assertFalse(r['follow']['tts_tail_cut'])
        self.assertEqual({k for k,r in self.b.items() if r['response']['tts_tail_cut']},{'p_wrong_wait','p_switch_weather'})
        self.assertEqual({k for k,r in self.b.items() if r['response']['tts_replacement']},{'p_stop','p_wrong_wait','b_en','b_dui'})
        self.assertFalse(any(r['response']['tts_replacement'] or r['response']['tts_tail_cut'] for r in self.c.values()))

    def test_ack(self):
        ack = [self.c[k]['response'] for k in ('p_stop','p_cancel','p_wrong_wait')]
        self.assertEqual([a['action'] for a in ack],['wait','stop','wait'])
        self.assertTrue(all(a['text']=='好的。' and a['source']=='local_barge' and a['llm_generated'] is False for a in ack))
        self.assertEqual(len({a['pcm_hash'] for a in ack}), 1)
        self.assertTrue(all(a['packet_ms']==[305.,160.] for a in ack))

    def test_reject_bad_hash_missing_cut_and_stale(self):
        for issue in ['hash','cut','stale']:
            row = json.loads((self.folder/'recovery.jsonl').read_text().splitlines()[0])
            if issue=='hash':
                row['files']['recovery_p_stop_inject.wav']='0'*64
            elif issue=='cut':
                row['events'] = [e for e in row['events'] if e['type']!='barge_in']
            else:
                row['timeline'].append(dict(epoch=1,order=9999,nbytes=480,accepted=False))
            with self.subTest(issue=issue), self.assertRaises(ValueError):
                audit.audit(self.folder,row,self.record)


if __name__=='__main__':
    unittest.main()
