"""Offline audit tests. All hypothetical H42 cases stay in memory."""
import copy
import json
import unittest
from types import SimpleNamespace

import audit_turns as a


class Paired(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base=a.inspect_run(a.BASE,'F32')

    def setUp(self):
        self.exp=r=copy.deepcopy(self.base)
        r['arm']='H42'
        env=r['env']
        env.update(APP_VARIANT='Hint42',TTS_HINT42='1')
        for k,v in env.items():
            env[k]=v.replace('/apps/Edge28/','/apps/Hint42/').replace('cycle32-turns','hint42-turns')
        self.c={c['key']:c for c in r['clauses']}
        for c in self.c.values(): c.update(state='cold',silent=0)
        self.src=src=self.c['s1_t12#0']
        src.update(proposed=True,silent=1)
        r['learned']['s1']=[(12,1,1)]
        self.table={src['signature']:src}
        self.hit=self.c['s1_t13#0']
        for key in ['s1_t13#0','s1_t14#0']:
            c=self.c[key]
            c.update(attempts=1,prior=[],tts_ms=c['tts_ms']-500)
            self.assertEqual([],self.check_hint(c))
        self.c['s1_t01#0']['tts_ms']+=2

    def check_hint(self,c,**overrides):
        meta=dict(state='promoted',first_index=1,proposed=False,silent=0)
        meta.update(overrides)
        turn=next(t for t in self.exp['turns'] if t['id']==c['turn'])
        issues=[]
        c.update(source=None,time_verified=False)
        a.verify_hint(c,meta,SimpleNamespace(variants=2),self.table,turn,issues)
        return issues

    def result(self):return a.compare(self.base,self.exp)

    def test_baseline(self):
        d=a.describe(self.base)
        self.assertEqual((d['turns'],d['clauses'],d['attempts'],d['retries']),(28,66,76,10))
        self.assertEqual(d['tail'],['s2_t06#2'])
        self.assertEqual(d['worker'],dict(ok=65,no_onset=5,broken_pipe=6,stall=1))
        self.assertEqual(d['unmatched_worker'],1)
        self.assertEqual(len(d['unknown_worker_or_prior']),6)

    def test_exact_and_no_input_output(self):
        d=self.result()
        self.assertEqual(d['verified_promotions'],['s1_t13#0','s1_t14#0'])
        self.assertEqual(d['verified_retries_saved'],2)
        self.assertEqual(d['verified_tts_saved_ms']['total'],1000)
        self.assertEqual(d['paired_overhead_ms']['first_per_socket']['total'],2)
        self.assertEqual(d['clause_pcm_equal'],66)
        self.assertFalse(d['clause_differences']['winner'])
        txt=json.dumps(d,ensure_ascii=False,allow_nan=False)
        self.assertNotIn(self.src['winner'],txt)
        self.assertNotIn(self.src['pcm'],txt)

    def test_end_to_end_in_memory(self):
        # Feed mock telemetry through the full H42 parser over real F32 WAVs.
        # Keep the comparison independent of simulated latency values.
        events=a.rows(a.BASE/'voice.jsonl')
        starts=a.rows(a.BASE/'starts.jsonl')
        log=a.logs(a.BASE)
        log['published']['s1']=[(12,1,1)]
        hints=a.h.Hints()
        offset=0
        retries=iter(log['retries']); log['retries']=[]
        with a.patch.dict(a.os.environ,self.exp['env'],clear=True):
            for turn in events:
                for _,e in turn['events']:
                    if e['type']!='tts_clause':continue
                    key=turn['id']+'#'+str(e['clause_idx'])
                    c=self.c[key];m={}
                    hints.begin(e['text'],c['seq'],('offline',0,24000),m)
                    e.update(m)
                    if c['proposed']:e['hint42'].update(proposed=True,silent=1)
                    old_retries=[next(retries) for _ in range(e['attempts']-1)]
                    if c['first']:
                        e['attempts']=1
                        e['hint42'].update(state='promoted',first_index=1)
                        log['blocks'][offset]=([], *log['blocks'][offset][1:])
                        log['worker_counts']['no_onset']-=1
                    else: log['retries'].extend(old_retries)
                    offset+=1
        with a.patch.object(a,'metadata',return_value=(self.exp['env'],self.exp['bins'],self.exp['kernel'])), \
             a.patch.object(a,'rows',side_effect=[events,starts]),a.patch.object(a,'logs',return_value=log):
            r=a.inspect_run(a.BASE,'H42')
        self.assertEqual(r['issues'],self.base['issues'])
        d=a.compare(self.base,r)
        self.assertEqual(d['verified_retries_saved'],2)
        self.assertEqual(d['verified_tts_saved_ms']['total'],0)

    def test_worker_or_session_drift(self):
        for reason in ['s1:publication_log_mismatch','worker_anchors_unaligned','retry_log_mismatch','s1_t12#0:missing_hint']:
            self.exp['issues'].append(reason)
            self.assertEqual(self.result()['verified_retries_saved'],0)
            self.exp['issues'].pop()
        self.exp['learned']['s1']=[]
        self.assertEqual(self.result()['verified_retries_saved'],0)

    def test_unknown_training_data(self):
        for key,value in [('silent',0),('proposed',False),('prior',['broken_pipe']),('worker_ok',False),('group','s2')]:
            with self.subTest(key=key):
                prev=self.src[key]; self.src[key]=value
                self.assertEqual(self.result()['verified_retries_saved'],0)
                self.src[key]=prev

    def test_pcm_winner_time_and_fallback(self):
        for key,value in [('pcm','changed'),('winner','changed'),('signature',('other',())),('time_verified',False),
                          ('good',False),('attempts',2),('worker_ok',False),('source',None)]:
            with self.subTest(key=key):
                prev=self.hit[key];self.hit[key]=value
                self.assertEqual(self.result()['verified_promotions'],['s1_t14#0'])
                self.hit[key]=prev

    def test_history_drift_and_missing_clause(self):
        self.exp['turns'][11]['asr']=['changed']
        self.assertEqual(self.result()['verified_retries_saved'],0)
        self.exp['clauses'].remove(self.hit)
        self.assertEqual(self.result()['missing_in_H42'],['s1_t13#0'])

    def test_reject_incompatible_pair(self):
        self.exp['env']['TTS_RETRY_ABORT_MS']='641'
        with self.assertRaisesRegex(ValueError,'environment_mismatch'):self.result()
        self.exp['env']['TTS_RETRY_ABORT_MS']='640'
        self.exp['bins'].clear()
        with self.assertRaisesRegex(ValueError,'binary_or_kernel'):self.result()

    def test_time_window_and_uncommitted(self):
        self.assertIn('s1_t13#0:unexpected_cold',self.check_hint(self.hit,state='cold',first_index=0))
        self.assertIn('s1_t13#0:invalid_order',self.check_hint(self.hit,state='bypass'))
        self.src['turn_start']-=a.h.TTL
        self.assertIn('s1_t13#0:ttl_bound_unknown',self.check_hint(self.hit))
        self.src['start_est']-=a.h.TTL
        self.assertIn('s1_t13#0:invalid_hint_time',self.check_hint(self.hit))
        self.src['turn']=self.hit['turn']
        self.assertIn('s1_t13#0:no_prior_matching_commit',self.check_hint(self.hit))
        self.table.clear()
        self.assertIn('s1_t13#0:no_prior_matching_commit',self.check_hint(self.hit))

    def test_adverse_latency_preserved(self):
        self.hit['tts_ms']+=1200
        self.assertEqual(self.result()['verified_tts_saved_ms']['total'],-200)


if __name__=='__main__': unittest.main()
