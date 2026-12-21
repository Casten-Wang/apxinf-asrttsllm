"""Offline archive regressions. Mutations are in memory only."""
from copy import deepcopy
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import compare_turns as c


def fixture(name, index):
    raw = c.rows(c.RUN/name/'voice.jsonl')[index]
    e = c.vt.decoded(raw)[-1]
    delta = [x for _, x in raw['events'] if x['type'] == 'llm_delta' and x['epoch'] == e['epoch']]
    return e, delta


class TestArchive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.run_b = c.audit(c.RUN/'warm18B-turns')

    def test_breal(self):
        s = self.run_b['summary']
        self.assertEqual((s['routes'],s['followups'],s['reported']), ({'model':28},26,0))
        self.assertEqual((s['hits'],s['verified_hits'],s['cached'],s['gap_hits']), (None,)*4)
        self.assertEqual(s['model_ttft'], {'n':28, 'median_ms':123.34})
        self.assertEqual((s['alias'],s['context']), ({'n':24,'passed':22}, {'n':24,'passed':12}))
        self.assertEqual(s['invalid_history'], c.IDS[4:14])
        self.assertEqual(s['alias_pass_review'], ['s1_t14'])
        json.dumps(self.run_b, allow_nan=False)

    def test_window_and_failure(self):
        rows = self.run_b['turns']
        self.assertIn('failed_clause',rows[3]['concerns'])
        self.assertEqual(rows[4]['prior_invalid'],['s1_t04'])
        self.assertIn('s1_t04',rows[4]['retained_risks'])
        self.assertTrue(rows[10]['orphan'])
        self.assertFalse(rows[10]['append'])
        self.assertEqual(rows[14]['prior_invalid'],[])
        self.assertEqual(rows[14]['retained_risks'],{})
        self.assertIsNone(rows[14]['append'])
        self.assertEqual(c.trim([('assistant','x','old'),('user','y','now')],16,True), [('user','y','now')])

    def test_shards_missing_and_duplicate(self):
        for i, missing in [('01','s2_t01'),('02','s1_t01')]:
            with self.assertRaisesRegex(ValueError,missing):
                c.audit(c.RUN/('matchB-turns-'+i))
        with self.assertRaisesRegex(ValueError, '缺少跑次目录'):
            c.audit(c.HERE/'absent-fixture')
        records = c.rows(c.RUN/'warm18B-turns/voice.jsonl')
        records[-1] = records[-2]
        with self.assertRaisesRegex(ValueError,'缺 .*s2_t14.*重复 .*s2_t13'):
            c.check_ids(records)
        with self.assertRaisesRegex(ValueError,'同一份'):
            c.compare(self.run_b,self.run_b)

    @unittest.skipUnless((c.RUN/'hybrid16-turns').is_dir(), 'optional Ah archive')
    def test_hybrid_reconnect(self):
        with self.assertRaisesRegex(ValueError, 'WS=14，阶段=56，计时=28'):
            c.audit(c.RUN/'hybrid16-turns')

    def test_pair_in_memory(self):
        # Exercise pairing independently of any future archive. No result is saved.
        other = deepcopy(self.run_b)
        other['voice_sha256'] = 'mutated-for-test'
        other['turns'][1]['asr'] = 'changed'
        other['turns'][2]['history_sha256'] = 'changed'
        other['turns'][14]['ttft_ms'] += 10
        pair = c.compare(self.run_b,other)
        self.assertIsNone(pair['rows'][1]['delta_ms'])
        self.assertIsNone(pair['rows'][2]['delta_ms'])
        self.assertIsNone(pair['rows'][3]['delta_ms'])
        self.assertEqual(pair['rows'][14]['delta_ms'],10)
        text = StringIO()
        with redirect_stdout(text):
            c.table(dict(runs=[self.run_b,other],pair=pair))
        self.assertEqual(text.getvalue().count('voice.jsonl#L'),56)

    def test_real_counter_gap_and_hit(self):
        e,d = fixture('devMK',8)
        self.assertEqual(c.route(e,d,'1'), ('model',None,False,85.92))
        u = e['metrics']['llm_usage']
        self.assertEqual(c.evidence(False,u,0,None,True,False,2), (False,1,1))
        prior = dict(source='model', prompt=u['prompt_tokens'], completion=u['completion_tokens'], commit='assumed_text')
        e,d = fixture('devMK',9)
        self.assertEqual(c.route(e,d,'1'), ('model',None,True,47.7))
        u = e['metrics']['llm_usage']
        self.assertEqual(u['kv_cached_tokens'],194)
        self.assertEqual(c.evidence(True,u,1,prior,True,False,3),(True,0,2))
        self.assertEqual(c.evidence(True,u,1,prior,None,False,3),(None,0,2))
        for count,p,append,po,seq in [(2,prior,True,False,3),(1,prior,True,True,3),(1,prior,False,False,3),
                                     (1,None,None,False,1),(1,dict(prior,source='local_calculation'),True,False,3),
                                     (1,dict(prior,commit='user_with_audio_notice'),True,False,3)]:
            with self.assertRaises(ValueError):
                c.evidence(True,u,count,p,append,po,seq)

    def test_partial_missing_and_time(self):
        e,d = fixture('devMK',9)
        u = e['metrics']['llm_usage']
        del u['kv_hit']
        with self.assertRaisesRegex(ValueError,'partial telemetry'):
            c.route(e,d,'1')
        e,d = fixture('warm18B-turns',1)
        u = e['metrics']['llm_usage']
        u['ttft_ms'] += 1
        with self.assertRaisesRegex(ValueError,'TTFT'):
            c.route(e,d,None)
        del u['ttft_ms']
        self.assertEqual(c.route(e,d,None), ('model',None,None,None))
        del e['metrics']['llm_usage']
        self.assertEqual(c.route(e,d,None), ('unknown',None,None,None))
        self.assertEqual(c.timing([None]), {'n':0,'median_ms':None})

    def test_local_and_calc(self):
        e,d = fixture('warm16C-barge',5)
        self.assertEqual(c.route(e,d,'1'),('local_barge','stop',None,None))
        e,d = fixture('warm17C-common',17)
        self.assertEqual(c.route(e,d,'1'),('local_no_tool','light',None,None))
        # The calculation envelope is synthetic, mirrored at all three locations.
        for x in [e,e['metrics'],*d]:
            x.pop('unavailable_action')
            x.update(reply_source='local_calculation',calculation_op='add')
        self.assertEqual(c.route(e,d,'1'),('local_calculation','add',None,None))
        d[0]['tool_executed'] = True
        with self.assertRaisesRegex(ValueError,'镜像'):
            c.route(e,d,'1')

    def test_corrections_and_ambiguity(self):
        def flags(k,s):
            return c.risk_flags(k,s,[])
        self.assertFalse(flags('s1_t10','你以前住在北京，现在不在北京，住在上海。'))
        self.assertFalse(flags('s1_t13','你叫小刚，住在上海，不能吃香菜。'))
        self.assertTrue(flags('s1_t13','你叫小刚，住在上海，可以吃香菜。'))
        self.assertTrue(flags('s1_t10','你不住在上海，现在还住在北京。'))
        self.assertTrue(flags('s1_t13','你现在叫小明，后来又叫小刚。'))
        self.assertFalse(flags('s2_t08','第二步最早叫整理笔记，现在叫练习口语。'))
        self.assertTrue(flags('s2_t08','第二步最早叫练习口语，现在叫整理笔记。'))
        self.assertTrue(flags('s2_t14','第二步检查作业，第四步练习口语。'))
        self.assertTrue(flags('s2_t10','总时间至少两个小时。'))
        self.assertTrue(flags('s1_t06','你不能吃香菜。你不能吃香菜。'))
        self.assertTrue(c.risk_flags('s1_t14','住在上海。',[('s1_t13','住在上海！')]))


if __name__ == '__main__':
    unittest.main()
