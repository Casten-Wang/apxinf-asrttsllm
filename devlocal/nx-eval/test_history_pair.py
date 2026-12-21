"""Synthetic, offline regression for the prompt AFTER a history write."""
import copy
import unittest

import assess
from test_assess import fixture, fake_read, match


def transcript():
    return [fixture(f's1_t{i:02d}', 's1') for i in range(1, 6)]


def alter(rows, metrics, event=False):
    result=copy.deepcopy(rows)
    if event:
        result[1]['events'].append([80, dict(type='llm_final', metrics=metrics)])
    else:
        result[1]['metrics'].update(metrics)
    return result


class HistoryPair(unittest.TestCase):
    def test_commit_only_affects_later_pairs(self):
        raw=transcript()
        arms=[raw, alter(raw, {'history_uncommitted': True}),
              alter(raw, {'history_status': 'user_with_audio_notice'}, event=True)]
        for i, left in enumerate(arms):
            for j, right in enumerate(arms):
                with self.subTest(left=i, right=j):
                    pairs=match(left, right)
                    self.assertTrue(all(p['eligible'] for p in pairs[:2]))
                    for p in pairs[2:]:
                        self.assertEqual(p['eligible'], i==j)
                        if i!=j:
                            self.assertIn('history_mismatch', p['excluded'])
                            self.assertFalse(p['matched'])
                            self.assertNotIn('delta_voice_ms', p)

    def test_event_and_row_are_equivalent_and_new_session_resets(self):
        raw=transcript()+[fixture('s2_t01','s2'), fixture('s2_t02','s2'), fixture('x')]
        for metrics in ({'history_uncommitted':True},{'history_status':'user_with_audio_notice'}):
            row=alter(raw, metrics)
            event=alter(raw, metrics, event=True)
            self.assertTrue(all(p['eligible'] for p in match(row,event)))
            self.assertTrue(all(p['eligible'] for p in match(raw,row) if p['group']!='s1'))

    def test_invalid_or_conflicting_states_taint_next_input(self):
        raw=transcript()
        for metrics in ({'history_uncommitted':'false'}, {'history_status':'unexpected'},
                        {'history_uncommitted':True, 'history_status':'user_with_audio_notice'}):
            records=alter(raw,metrics)
            self.assertFalse(any(p['eligible'] for p in match(records,records)[2:]))
        conflict=alter(alter(raw, {'history_uncommitted':True}), {'history_uncommitted':False}, event=True)
        rows=fake_read('R', conflict)
        self.assertTrue(rows[1]['performance'])
        self.assertEqual(rows[1]['history_commit'],'unverified')
        self.assertTrue(all('unverified_history' in r['failures'] for r in rows[2:]))

    def test_standard_hash_unchanged(self):
        raw=transcript()
        rows=fake_read('R', alter(raw,{'history_uncommitted':False}))
        history=[]
        for r in rows:
            self.assertEqual(r['history_sha256'], assess.digest([r['prior'],history,{}]))
            history.append(dict(asr=r['asr'],reply=r['reply'],eligible=r['performance']))


if __name__=='__main__':
    unittest.main()
