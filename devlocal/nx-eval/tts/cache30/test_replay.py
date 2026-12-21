"""Read-only tests with in-memory mutations. No service startup or audio creation."""
import copy
import unittest
from unittest.mock import patch
import evidence as ev
import replay as sim


def clause(key='A', size=4800):
    return dict(text=key, primary=key, tts_text=key, continuation=False, index=0,
                ref=key, attempts=1, failed=False, tail_cut=False, flags=[], error=None,
                active_ms=100, pcm_bytes=size, packet_bytes=[size], pcm_sha256=ev.sha(key.encode()),
                tts_ms=25, native=dict(text=key,complete=True,total_ms=23))


def turn(keys='A', **kw):
    t=dict(connection='1', voice='v1', sample_rate=24000, settings='config1', worker_generation='worker1',
           delivered=True, adopted=True, cancelled=False, playback_ack=True,
           clauses=[dict(clause(k), index=i) for i,k in enumerate(keys)])
    t.update(kw)
    return t


def run(turns, entries=4, size=50000, item=15000, **kw):
    return sim.simulate(turns,entries,size,item,**kw)


class Replay(unittest.TestCase):
    def test_disabled_and_invalid(self):
        for key in ('entries','size','item'):
            self.assertEqual(run([turn(),turn()],**{key:0})['hits'],0)
            with self.assertRaises(ValueError):
                run([turn()],**{key:-1})

    def test_no_reuse_across_scope_or_back(self):
        for key,val in dict(connection='2',voice='v2',sample_rate=16000,settings='other',worker_generation='w2').items():
            self.assertEqual(run([turn(),turn(**{key:val}),turn()])['hits'],0,key)

    def test_key(self):
        for key,val in dict(text='a',primary='A。',continuation=True).items():
            a=turn()
            a['clauses'][0][key]=val
            self.assertEqual(run([turn(),a])['hits'],0,key)

    def test_no_same_turn_replay(self):
        self.assertEqual(run([turn('AA')])['hits'],0)
        self.assertEqual(run([turn('AA'),turn()])['hits'],1)

    def test_missing_proof(self):
        for t in (turn(playback_ack=None),turn(worker_generation=None)):
            self.assertEqual(run([t,t])['hits'],0)
            self.assertEqual(run([t,t],require_proof=False)['hits'],1)
        self.assertEqual(run([turn(playback_ack=False), turn()])['hits'],0)

    def test_cancelled_or_unadopted(self):
        for t in (turn(cancelled=True),turn(delivered=False),turn(adopted=False)):
            self.assertEqual(run([turn(), t])['hits'],0)
            self.assertEqual(run([t,turn()])['hits'],0)

    def test_unclean_source(self):
        for key,val in dict(failed=True,error='worker',tail_cut=True,attempts=2,active_ms=0,
                            flags=['truncated'],packet_bytes=[4799,1],pcm_bytes=42,native=None,
                            tts_text='A！').items():
            a=turn()
            a['clauses'][0][key]=val
            self.assertEqual(run([a,turn()])['hits'],0,key)
        a=turn()
        a['clauses'][0]['native']['complete']=False
        self.assertEqual(run([a,turn()])['hits'],0)

    def test_no_lookahead_or_false_pcm_claim(self):
        for key,val in dict(pcm_sha256='other',packet_bytes=[2400,2400],tail_cut=True).items():
            t=turn()
            t['clauses'][0][key]=val
            q=run([turn(),t]); self.assertEqual((q['hits'],q['equal']), (1,0),key)

    def test_turn_policy(self):
        t=turn('AB'); t['clauses'][1]['attempts']=2
        for mode,expected in [('clause',1),('commit',1),('turn',0)]:
            self.assertEqual(run([t,turn()],source=mode)['hits'],expected)
        t['clauses'][1]['tail_cut']=True
        self.assertEqual(run([t,turn()],source='commit')['hits'],0)

    def test_eviction_and_budgets(self):
        for kw in [dict(entries=2),dict(size=9600)]:
            q=run([turn(k) for k in 'ABACAB'],**kw)
            self.assertEqual((q['hits'], q['evictions'],q['peak_bytes'],q['peak_entries']),(2,2,9600,2))
            self.assertEqual([p['source'] for p in q['pairs']],['A','A'])
        self.assertEqual(run([turn(),turn()],item=4799)['oversize'],2)
        self.assertEqual(run([turn(),turn()],size=4799)['oversize'],2)


class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = sim.calculate(ev.load())
        cls.raw = ev.ev.records(ev.BASE/'voice.jsonl')

    def test_actual_counts(self):
        c=self.data['counts']
        self.assertEqual([c[k] for k in ['clauses','clean','cut','failed','retried','adopted']], [77,61,11,1,4,28])
        p=self.data['policies']
        self.assertEqual([p[k]['hits'] for k in ['strict','clause','commit','turn','clause_later']], [0,14,11,4,6])
        self.assertEqual([p['clause'][k] for k in ['equal','sample_bytes','packets','first']], [14,654240,84,8])
        self.assertEqual([q[0]['hits'] for q in self.data['capacity']], [0,2,5,11,12,13,13,14,11,14])
        self.assertEqual(self.data['native']['excess_records'],1)
        self.assertEqual(sum(t['queue_end_minus_final_ms']>0 for t in self.data['turns']),24)
        self.assertIn('有 7 次的来源句',sim.report(self.data))

    def test_archive_pairs(self):
        pairs=self.data['repeats']
        self.assertEqual(len(pairs),17)
        self.assertTrue(all(p['same_key'] and p['same_pcm'] and p['same_packets'] for p in pairs))
        self.assertEqual(sum(not p['both_clean'] for p in pairs),3)
        self.assertTrue(all(p['source'][:2]==p['target'][:2] for p in pairs))
        self.assertNotIn('s2_t09/1',[p['target'] for p in pairs])

    def test_reject_broken_archive(self):
        for mutation in ('epoch','packet','reply','idle','barge','continuation'):
            rows=copy.deepcopy(self.raw)
            r=rows[0]
            if mutation=='epoch': r['metrics']['epoch']=2
            if mutation=='packet': r['timeline'][0][-1]+=2
            if mutation=='reply': r['reply']='other'
            if mutation=='idle': r['events'].pop()
            if mutation=='barge': r['barge']=1
            if mutation=='continuation': next(e for _,e in r['events'] if e['type']=='tts_clause')['text']='other'
            records=ev.ev.records
            with patch.object(ev.ev,'records',lambda p:rows if p.name=='voice.jsonl' else records(p)):
                with self.assertRaises(ValueError,msg=mutation): ev.load()

    def test_reject_native_mismatch(self):
        log=(ev.BASE/'tts.log').read_text().replace("text='好的。'", "text='改变。'",1)
        with self.assertRaisesRegex(ValueError,'native_text_order'):
            ev.native_summary(self.data['turns'],log)


if __name__ == '__main__':
    unittest.main()
