"""CPU-only protocol tests and checks against the supplied U0 and KU files."""
import unittest
import audit as a
import isolate as i


class Review(unittest.TestCase):
    def test_observed(self):
        m=a.audit(a.ROOT/'runs/llmU0',a.ROOT/'runs/llmKU')
        for key, counts in [('fixed',[(2,2),(3,3),(5,10),(7,9)]),('differential',[(16,16),(1,1),(2,6),(1,2)])]:
            self.assertEqual([(k['matched'],k['n']) for k in m[key]['summary'].values()],counts)
            self.assertLessEqual(m[key]['prompt_only_projection']['capped_tail_range'][1],64)
        d=m['fixed']['prompt_only_projection']
        self.assertEqual((d['observed_reused'],d['capped_reused']),(4332,4293))
        self.assertEqual(set(i.TARGETS),{t['case'] for t in m['fixed']['rows'] if not t['exact']})

    def test_lineage(self):
        self.assertEqual(a.lineage(100,109,None),('direct',100))
        self.assertEqual(a.lineage(125,125,100),('inherited',100))
        self.assertEqual(a.lineage(125,100,100),('prefill_only',None))
        self.assertEqual(a.lineage(125,0,100),('cold',None))

    def test_plan(self):
        requests=list(i.plan(i.fixtures(),i.TARGETS,False))
        self.assertEqual(len(requests),21)
        for j in range(0,len(requests),3):
            cold,seed,hit=(r[-1] for r in requests[j:j+3])
            self.assertEqual(seed['max_tokens'],1)
            self.assertEqual(seed['messages'],hit['messages'][:-2])
            self.assertEqual(seed['kv_session_id'],hit['kv_session_id'])
            self.assertEqual(seed['kv_turn']+1,hit['kv_turn'])
            self.assertEqual(cold,dict(hit,kv_session_id=cold['kv_session_id'],kv_reset=True))

    def test_simulated_report(self):
        for fault in ['none','wrong_id','wrong_cut','invalid_seed']:
            requests=list(i.plan(i.fixtures(),['outing-5'],True))
            def fake(req):
                pos=req['kv_turn']
                seed=req['kv_reset']
                target=req['max_tokens']>1
                ids=[2] if not target else [2,3]
                if target and not seed and fault=='wrong_id':
                    ids[0]=8
                return dict(text='示例', usage=dict(kv_hit=not seed,kv_reason='reset' if seed else 'hit',
                    prompt_tokens=pos*40,kv_cached_tokens=0 if seed else (pos-1)*40+int(fault=='wrong_cut'),
                    completion_tokens=len(ids),kv_token_ids=ids,ttft_ms=40,
                    kv_last_sample=9 if target or fault=='invalid_seed' else 2))
            if fault in ['wrong_cut','invalid_seed']:
                with self.assertRaises(ValueError):
                    i.replay(requests,fake)
            else:
                report=i.replay(requests,fake)
                self.assertEqual(report['exact'],fault=='none')
                self.assertEqual(set(report['summary']['outing-5']),{'cold','direct','chain'})


if __name__=='__main__':
    unittest.main(verbosity=2)
