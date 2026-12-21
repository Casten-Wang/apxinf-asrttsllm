import copy
import json
import unittest

import audit as a


class C20(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = a.build()
        cls.b = cls.results['batches']
        cls.raw = a.rows(a.RUN/'matchC13-recovery'/'recovery.jsonl')

    def test_coverage(self):
        self.assertEqual(self.b['fitAs']['missing_inputs'],['w03_fruits','n02_short_command'])
        self.assertIsNone(self.b['fitAs']['summary'])
        self.assertEqual(self.b['warm14B-common']['paced_count'],25)
        self.assertEqual(self.b['warm14B-common']['frozen']['technical'],24)
        self.assertEqual(a.build(['matchB-turns-02'])['batches']['matchB-turns-02']['observed'],14)

    def test_summary(self):
        c = self.b['fitC11v13']
        s = c['summary']
        self.assertEqual((c['connections'],s['model'],s['local'],s['hits'],s['adopt']),(4,3,1,0,3))
        self.assertEqual(s['voice']['p50'],882.845)
        self.assertEqual(s['model_voice']['p50'],874.48)
        self.assertEqual(s['model_ttft']['n'],3)
        self.assertEqual(s['local_voice']['p50'],891.21)
        for name in ['fitCap06','fitF10']:
            self.assertEqual([x['reply'] for x in c['rows']],[x['reply'] for x in self.b[name]['rows']])

    def test_counter_gap_and_disabled(self):
        for name,n,visible in [('fitZP04',5,4),('fitFlow09',4,3),('devMK',5,4)]:
            s = self.b[name]['summary']
            self.assertEqual((s['counter'],s['gap'],s['hits']),(n,1,visible))
        self.assertIsNone(self.b['fitAc']['summary']['hits'])
        self.assertEqual(self.b['fitZ23']['summary']['reasons'],{'disabled':4})
        self.assertEqual(self.b['fitFlow09']['frozen']['strict_alias'],0)

    def test_recovery(self):
        b = self.b['matchC13-recovery']
        self.assertEqual((len(b['cancelled']),b['gw_stages'],b['connections']),(4,20,8))
        self.assertEqual((b['summary']['model'],b['summary']['local'],b['summary']['adopt']),(13,3,13))
        s = b['follow']
        self.assertEqual((s['model'],s['hits'],s['cached'],s['prompt_on_hits'],s['gap']),(8,5,611,881,0))
        self.assertTrue(all(x['audio_ok'] for x in b['rows']))
        self.assertEqual(b['rows'][0]['action'],'wait')

    def test_barge_window(self):
        b = self.b['warm16C-barge']
        self.assertEqual((b['frozen']['correct'],b['frozen']['cuts'],b['summary']['finals']),(9,5,8))
        self.assertEqual(b['incomplete'],['noise_babble_m18dbfs_3s','p_switch_weather'])
        self.assertEqual([x['pcm_ms'] for x in b['rows'] if x['source']=='unconfirmed'],[1575,1035])
        self.assertFalse(b['suffix_verified'])
        self.assertTrue(b['exact_path_verified'])

    def test_route_boundaries(self):
        for text in ('请不要把客厅的灯打开。','请把客厅的灯打开？','请把客厅的灯打开，再给我讲故事。','他说“开灯”。','怎么设置闹钟？','写一条短信给妈妈','等等，你先解释一下。'):
            self.assertIsNone(a.route(text,True))
        for text,key in [('把床头灯打开吧','light'),('明早七点设置一个闹钟','alarm'),('给妈妈发短信','sms')]:
            self.assertEqual(a.route(text)[1],key)
        self.assertIsNone(a.route('听一下。'))
        self.assertEqual(a.route('听一下。',True)[1],'wait')
        self.assertEqual(list(a.probe()['common']['matches']),['n02_short_command'])
        self.assertFalse(a.probe()['turns']['matches'])

    def test_tampered_local(self):
        events = self.raw[0]['events']
        for key,val in [('llm_generated',True),('tool_executed',True),('llm_ttft_ms',0),('llm_usage',{}),('barge_action','stop')]:
            e = copy.deepcopy(next(e for e in events if e['type']=='llm_final'))
            e['metrics'][key] = val
            with self.assertRaises(ValueError):a.verify_local(e,events,a.route('听一下。',True))

    def test_reject_missing_or_duplicate(self):
        for op in ('missing','duplicate','cut'):
            r = copy.deepcopy(self.raw[0])
            if op=='duplicate':r['events'].append(next(e for e in r['events'] if e['type']=='llm_final'))
            else:r['events'] = [e for e in r['events'] if e['type']!=('barge_in' if op=='cut' else 'llm_final')]
            with self.assertRaises(ValueError):a.recovery_epochs(r)

    def test_kv_integrity(self):
        e = [e for e in self.raw[3]['events'] if e['type']=='llm_final'][-1]
        for prior,n in [({'source':'local'},0),({'source':'model','prompt':118},0),({'source':'model','prompt':119},1)]:
            with self.assertRaises(ValueError):a.recover_kv(e,prior,n)
        for k in ('kv_hit','kv_hits','kv_cached_tokens','kv_reason'):
            invalid = copy.deepcopy(e)
            del invalid['metrics']['llm_usage'][k]
            with self.assertRaises(ValueError):a.recover_kv(invalid,{'source':'model','prompt':119},0)

    def test_future_plan(self):
        for part in ('common','turns'):
            ids = a.PLANS[part]
            label = 'warm17C-'+part
            a.plan_check(label,'C11',ids,True)
            for arm,plan,wrapped in [('B',ids,True),('C11',ids,False),('C11',ids[:-1],True),('C11',ids[::-1],True)]:
                with self.assertRaises(ValueError):a.plan_check(label,arm,plan,wrapped)
        for names in (['fitB03','fitB03'],['../fake'],['not-archived-C20']):
            with self.assertRaises(ValueError):a.build(names)

    def test_export(self):
        self.assertIn('611 / 881',a.render(self.results))
        self.assertEqual(json.loads(json.dumps(self.results))['batches']['fitC11v13']['arm'],'C11')


if __name__=='__main__': unittest.main()
