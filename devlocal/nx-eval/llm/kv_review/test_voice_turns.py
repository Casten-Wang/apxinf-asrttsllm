"""Archive-only verification, including intentional in-memory corruptions."""
from copy import deepcopy
import json
from unittest import TestCase,main
from unittest.mock import patch
import long09_review as long
import voice_turns as vt


class Long(TestCase):
    def test_real(self):
        d=long.audit()
        self.assertEqual((d['pairs'],d['exact'],d['hits'],d['full'],d['cached']),(42,42,34,34,16070))
        self.assertEqual(d['reasons'],dict(hit=34,reset=4,history=4))
        self.assertEqual(d['capped_lines'],[18,39])
        self.assertEqual(d['timings']['saved_ms'],113.66)

    def test_independent_difference_and_tamper(self):
        d=long.audit()
        data=long.rows(long.RUN/'long09/long.jsonl')
        args=d['plan_sha256'],[248046,248044,1,130073]
        data[22]['out']['token_ids'][0]+=1
        self.assertEqual(long.compare(data,*args)['hit_exact'],33)
        data[22]['out']['kv_cached_tokens']+=1
        with self.assertRaises(ValueError):long.compare(data,*args)
        with self.assertRaises(ValueError):long.compare(data[:-1],*args)


class Voice(TestCase):
    def setUp(self):
        self.path=vt.RUN/'fitZP04'
        self.data=vt.rows(self.path/'voice.jsonl')

    def analyze(self):
        with patch.object(vt,'rows',return_value=self.data):return vt.analyze(self.path)

    def change(self,index,**fields):
        r=self.data[index]
        next(e for _,e in r['events'] if e['type']=='llm_final')['metrics']['llm_usage'].update(fields)
        r['metrics']['llm_usage'].update(fields)

    def test_voice_and_counter(self):
        r=self.analyze()
        self.assertEqual((r['gw_stages'],r['all']['hits'],r['all']['gap_hits'],r['last_counter'],r['min_model_calls']),(9,4,1,5,10))
        self.assertEqual((r['turns']['cached'],r['followups']['active'],r['followups']['hits']),(893,5,4))
        self.assertEqual((r['turns']['shadow_extra'],r['turns']['discard'],r['turns']['adopt']),(2,0,6))
        self.assertEqual(r['turns']['past_user_pass'],4)
        self.assertEqual(r['records'][4]['reason'],'reset')
        self.assertEqual(r['records'][4]['gap_hits'],1)
        self.assertEqual(r['turns']['timing']['hits']['voice_ms']['p50'],914.44)

    def test_active_full_disabled_unreported_and_local(self):
        a,b,c,d=[vt.analyze(vt.RUN/x) for x in ['devMK','devP','fitB03','fitCap06']]
        self.assertEqual((a['turns']['cached'],a['turns']['beyond_prompt'],a['turns']['clean']),(930,37,6))
        self.assertEqual([i[0] for i in a['issues']],[3,6])
        self.assertEqual((b['turns']['reported'],b['turns']['active']),(6,0))
        self.assertEqual((c['all']['reported'],c['last_counter']),(0,None))
        self.assertEqual((d['local_stage'],d['all']['active'],d['all']['sources']['local']),(1,3,1))
        self.assertIsNone(d['records'][2]['ttft_ms'])

    def test_double_final_not_double_metrics(self):
        r=self.data[4]
        old=next(pair for pair in r['events'] if pair[1]['type']=='llm_final')
        r['events'].append(deepcopy(old))
        with self.assertRaisesRegex(ValueError,'event count'):vt.decoded(r)
        r['replies']=2
        self.assertEqual(len(vt.decoded(r)),2)

    def test_audio_or_uncommitted_breaks_clean_chain(self):
        r=self.data[4]
        for e in [r]+[e for _,e in r['events'] if e['type']=='llm_final']:
            e['metrics']['history_uncommitted']=True
        out=self.analyze()
        self.assertEqual(out['clean_followups']['finals'],0)
        self.assertEqual(out['followups']['hits'],4)

    def test_invalid_usage(self):
        for patch_data in [dict(kv_hits=1),dict(kv_cached_tokens=177),dict(kv_reason='reset'),dict(kv_hit=1),dict(kv_cached_tokens=0)]:
            with self.subTest(patch_data),self.assertRaises(ValueError):
                self.setUp()
                self.change(5,**patch_data)
                self.analyze()

    def test_mirror_gateway_and_client_rejection(self):
        self.data[0]['metrics']['ttfa_ms']+=1
        with self.assertRaisesRegex(ValueError,'mirror'):self.analyze()
        next(e for _,e in self.data[0]['events'] if e['type']=='llm_final')['metrics']['ttfa_ms']+=1
        with self.assertRaisesRegex(ValueError,'gateway log'):self.analyze()
        self.setUp()
        self.data[0]['voice_ms']+=.1
        with self.assertRaisesRegex(ValueError,'playback'):self.analyze()

    def test_explicit_discard_not_counted_twice(self):
        r=self.data[-1]
        for event in [r]+[e for _,e in r['events'] if e['type']=='llm_final']:
            event['metrics'].update(spec_adopt=0,spec_discard=1,spec_adopt_rate=.625)
        stages,audio,connections=vt.gateway((self.path/'gw.log').read_text())
        audio[-1][1]['spec_adopt']='0'
        with patch.object(vt,'gateway',return_value=(stages,audio,connections)):
            result=self.analyze()
        t=result['turns']
        self.assertEqual((t['adopt'],t['discard'],t['shadow_extra']),(5,1,2))
        self.assertEqual(result['records'][-1]['shadow_attempts'],8)

    def test_missing_final_uncouples_stage_links(self):
        r=self.data[-1]
        r['events']=[(t,e) for t,e in r['events'] if e['type']!='llm_final']
        r.update(replies=0,final_ms=None,reply='',metrics={})
        result=self.analyze()
        self.assertFalse(result['aligned'])
        self.assertEqual(result['missing_finals'],[9])
        self.assertTrue(all(x['gw_line'] is None for x in result['records']))
        self.assertEqual(result['followups']['hits'],3)

    def test_spec_rate_and_orphan(self):
        self.assertEqual(vt.unique_attempts(2,.5),4)
        self.assertIsNone(vt.unique_attempts(0,0))
        self.assertIsNone(vt.unique_attempts(1,.0001))
        with self.assertRaises(ValueError):vt.unique_attempts(1,.6)
        hist=[('user','问'),('assistant','答')]*10+[('user','再问')]
        self.assertEqual(vt.trim(hist,10,False)[0][0],'assistant')
        self.assertEqual(vt.trim(hist,10,True)[0][0],'user')

    def test_real_shard_audio_independent_of_text(self):
        path=vt.RUN/'matchB-turns-01'
        if not path.exists():self.skipTest('optional matched archive')
        result=vt.analyze(path)
        t=result['turns']
        self.assertTrue(result['aligned'])
        self.assertEqual((t['audio_ok'],t['history_checked'],t['clean'],t['append'],t['orphan']),(10,14,0,9,4))
        self.assertEqual((t['shadow_extra'],t['adopt'],t['discard'],t['reported']),(5,14,0,0))
        self.assertEqual([x['seq'] for x in result['records'] if x['tail_cut']],[1,2,7])
        self.assertEqual([x['seq'] for x in result['records'] if x['failed']],[4])
        self.assertEqual([x['seq'] for x in result['records'] if x['lexical'] is False],[10])
        self.assertEqual([x['seq'] for x in result['records'] if x['orphan']],[11,12,13,14])

    def test_match_shard_plan(self):
        catalog={x['id']:x for x in json.loads((vt.ROOT/'catalog.json').read_text())}
        for k,g in enumerate(vt.SESSIONS,1):
            data=[dict(r,eos=False,tag=r['id']) for r in catalog.values() if r['group']==g]
            self.assertEqual(len(data),14)
            inv=dict(parts='all',commands=['voice.py '+' '.join(r['id'] for r in data)])
            label='matchExample-turns-0'+str(k)
            vt.plan(label,inv,catalog,data)
            with self.assertRaises(ValueError):vt.plan(label,inv,catalog,data[:-1])
            with self.assertRaises(ValueError):vt.plan(label,inv,catalog,list(reversed(data)))
            with self.assertRaises(ValueError):vt.plan(label,dict(parts='all',commands=['voice.py '+data[0]['id']]),catalog,data[:1])


if __name__=='__main__':main()
