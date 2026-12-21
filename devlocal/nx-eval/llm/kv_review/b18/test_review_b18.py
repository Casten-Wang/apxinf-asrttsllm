import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import review as rv


class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = rv.build('matchB', 'B')
        cls.turns = {x['id']:x for x in cls.d['rows']}

    def test_artifacts(self):
        self.assertEqual(rv.render(self.d), (HERE/'turns.md').read_text())
        self.assertEqual(self.d, json.loads((HERE/'evidence.json').read_text()))
        self.assertEqual([p['voice_sha256'] for p in self.d['sources']], [
            'd8365d228e93aeebfbbdeb9f625604245612a8253a0bc238cf01cb44ddd2befb',
            'f1a217dc44cf8a29696cc44cc5c35fa18d0d4b0805b1238521fab001a79cc1ad'])

    def test_frozen(self):
        keys = ('technical','asr_exact','context','aliases','history_eligible','strict_alias')
        for g,want in [('s1',(3,13,12,11,1,1)),('s2',(14,11,12,11,12,11)),('all',(17,24,24,22,13,12))]:
            self.assertEqual(tuple(self.d['groups'][g]['frozen'][k] for k in keys),want)
        self.assertEqual([k for k,x in self.turns.items() if x['frozen']['alias_pass'] is False],['s1_t10','s2_t09'])
        self.assertEqual([k for k,x in self.turns.items() if x['frozen']['asr_edits']],['s1_t09','s2_t03','s2_t04','s2_t08'])

    def test_failure_stops_at_session_boundary(self):
        for ident,x in self.turns.items():
            expected = []
            if ident == 's1_t04':expected = ['failed_clause']
            if 's1_t04' < ident < 's2':expected = ['unverified_history']
            self.assertEqual(x['frozen']['failures'],expected)
        fault, = self.turns['s1_t04']['frozen']['clauses_flagged']
        self.assertEqual((fault['text'],fault['error'],fault['audio_ms']),('。','no_speech_onset',0))

    def test_trim_and_roles(self):
        self.assertEqual([k for k,x in self.turns.items() if x['assistant_only']],['s1_t13','s1_t14','s2_t13'])
        s = self.turns['s2_t13']['sources'][2]
        self.assertEqual((s['user'],s['assistant']),([],['s2_t04','s2_t06','s2_t11']))
        self.assertEqual(self.turns['s2_t10']['sources'][0]['assistant'],[])
        self.assertEqual(self.turns['s2_t10']['sources'][0]['user'],['s2_t09'])
        for ident,x in self.turns.items():
            self.assertEqual(x['orphan'],int(ident[-2:])>=11)

    def test_packet_alignment(self):
        self.assertTrue(all(x['frozen']['clause_match'] for x in self.turns.values()))
        self.assertEqual([k for k,x in self.turns.items() if x['tail_cut']],
                         ['s1_t01','s1_t02','s1_t07','s2_t02','s2_t03','s2_t06','s2_t11','s2_t12'])
        r = self.turns['s2_t03']['frozen']
        self.assertTrue(r['context_pass'])
        c, = r['clauses_flagged']
        self.assertEqual((c['packets'],c['start'],c['end'],c['active_5ms_windows'],c['full_windows']),(1,17160,19680,4,21))

    def test_no_hit_inference(self):
        self.assertTrue(all(p['aligned'] and p['connections']==1 for p in self.d['sources']))
        self.assertTrue(all(x['source']=='model' and x['hit'] is None and x['counter_delta'] is None and
                            not x['frozen']['tool_markers'] for x in self.turns.values()))
        self.assertEqual(self.d['groups']['all']['all_turns']['shadow_extra'],7)

    def test_labels_and_missing(self):
        with self.assertRaises(ValueError):rv.sources('matchB','Ah')
        with self.assertRaises(ValueError):rv.sources('../matchB','B')
        with patch.object(Path, 'is_dir', return_value=False):
            with self.assertRaises(ValueError):rv.sources('matchB','B')
        with patch.object(Path, 'is_dir', return_value=True):
            with self.assertRaises(ValueError):rv.sources('matchB','B')

    def test_block_selection_only(self):
        for prefix,arm in [('warm18B','B'), ('warm17C','C11'), ('hybrid16','Ah')]:
            name = prefix+'-turns'
            with patch.object(Path, 'is_dir', lambda p:p.name==name), patch.object(rv,'load',return_value={'arm':arm}):
                self.assertEqual(rv.sources(prefix,None),([rv.cp.RUN/name],arm))


if __name__ == '__main__':
    unittest.main()
