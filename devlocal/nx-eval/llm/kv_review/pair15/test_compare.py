"""Read only local archives. No board access and no generated transcripts."""
import unittest
from pathlib import Path
import sys
import re
sys.path.insert(0,str(Path(__file__).resolve().parent))
import compare as c


def dev(label):
    p=c.RUN/label
    inv=c.load(p/'invocation.json')
    app=Path(inv['app']).name
    audit=c.engine(p,app)
    return c.annotate(label,inv['arm'],app,c.rows(p/'voice.jsonl'),None,audit)


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p=c.RUN/'matchB-turns-01'
        cls.info,cls.data=c.read_archive(cls.p,'B')
        cls.po=dev('fitZP04')
        cls.full=dev('devMK')

    def test_real_b(self):
        a=c.stats(self.data)
        self.assertEqual((a['n'],a['model'],a['hits'],a['delta'],a['orphan']),(14,14,None,None,4))
        self.assertEqual((a['lexical'],a['lexical_n'],a['audio'],a['shadow_extra']),(11,12,10,5))
        self.assertFalse(self.data[9]['lexical'])
        self.assertEqual(self.data[-1]['assistant_only'],[['香菜']])
        self.assertIn('s1_t13',self.data[-1]['sources'][-1]['assistant'])
        self.assertEqual(self.data[-1]['sources'][-1]['user'],[])
        self.assertEqual(self.data[5]['sources'][0]['user'],['s1_t02'])

    def test_split_vs_combined_plan(self):
        # Existing catalog only. This checks shape, not an unobserved board outcome.
        plan=[dict(c.CASES[k],eos=False) for g in c.GROUPS for k in c.IDS[g]]
        c.check_groups(plan,None)
        c.check_groups(plan[:14],'01')
        c.check_groups(plan[14:],'02')
        for wrong in (plan[14:]+plan[:14],plan[:14]*2,plan[:-1]):
            with self.assertRaises(ValueError):c.check_groups(wrong,None)
        with self.assertRaises(ValueError):c.check_groups(plan[:14],'02')

    def test_reject_overlap(self):
        with self.assertRaisesRegex(ValueError,'duplicate'):c.unique(self.data+self.data)
        with self.assertRaises(ValueError):c.read_archive(self.p,'A28')
        with self.assertRaises(ValueError):c.choose({},['B=matchB','B=warm14B'])
        # Reuse the existing archive path for abstract selection checks only.
        choices={('B','matchB'):{'01':self.p},('B','warm14B'):{None:self.p}}
        self.assertEqual(c.choose(choices,[])[0],{'B':[self.p]})
        with self.assertRaisesRegex(ValueError,'ambiguous'):c.choose({('B','matchB'):{'01':self.p},('B','other'):{'01':self.p}},[])
        self.assertEqual(c.choose(choices,['B=matchB'])[0],{'B':[self.p]})

    def test_legacy_adapter(self):
        p=c.RUN/'fitAc'
        before=c.hashfile(p/'voice.jsonl')
        audit=c.engine(p,'Ac')
        self.assertTrue(audit['aligned'])
        self.assertEqual([x['seq'] for x in audit['records']],[1,1])
        self.assertTrue(all(x['hit'] is None for x in audit['records']))
        self.assertEqual(c.hashfile(p/'voice.jsonl'),before)
        self.assertNotIn('seq',c.rows(p/'voice.jsonl')[0]['metrics'])

    def test_cumulative_vs_final(self):
        p=c.stats(self.po)
        self.assertEqual((p['reported'],p['hits'],p['cached'],p['delta'],p['gaps']),(6,4,893,5,1))
        self.assertEqual((self.po[1]['reason'],self.po[1]['cached'],self.po[1]['counter_delta']),('reset',0,1))
        self.assertEqual(c.stats(self.full)['cached'],930)
        disabled=c.stats(dev('devP'))
        self.assertEqual((disabled['reported'],disabled['active'],disabled['delta']),(6,0,0))
        # Partitioning one service never restarts its cumulative counter.
        self.assertEqual(c.stats(self.po[3:])['delta'],self.po[-1]['counter']-self.po[2]['counter'])

    def test_roster_keeps_version_identity(self):
        self.assertEqual(c.roster(['B']),('B','C11'))
        self.assertEqual(c.roster(['A28']),('A28','B','C11'))
        self.assertEqual(c.roster(['Ah']),('Ah','B','C11'))
        self.assertEqual(c.roster(['A28','Ah']),('Ah','A28','B','C11'))
        self.assertEqual(c.roster(['A28'],'Ah'),('Ah','B','C11'))
        for arm in c.BASELINES:
            d=c.build(baseline=arm)
            self.assertEqual(d['arms'],[arm,'B','C11'])
            self.assertTrue(all(a['arm'] in d['arms'] for a in d['archives']))
            for item in d['archives']:
                self.assertEqual(item['arm'],c.load(c.RUN/item['label']/'invocation.json')['arm'])

    def test_actual_fit_identities_and_kv(self):
        p=c.RUN/'fitAh06'
        self.assertEqual(c.identity(p,'Ah',False)[0],'Ac')
        with self.assertRaises(ValueError):c.identity(p,'A28',False)
        old=c.engine(p,'Ac')
        self.assertEqual((old['policy'],old['connections'],old['all']['reported']),('unreported',3,0))
        p=c.RUN/'fitC11v13'
        self.assertEqual(c.identity(p,'C11',False)[0],'Interrupt')
        fresh=c.engine(p,'Interrupt')
        self.assertEqual((fresh['policy'],fresh['connections'],fresh['all']['reported']),('prompt-only',4,3))
        self.assertEqual([x['reason'] for x in fresh['records']],['reset','reset','local','reset'])
        self.assertEqual((fresh['all']['hits'],fresh['last_counter'],fresh['all']['gap_hits']),(0,0,0))
        self.assertIsNone(fresh['records'][2]['ttft_ms'])

    def test_pinned_ac_context(self):
        import check_history
        report=check_history.review()
        self.assertEqual([x['arm'] for x in report['fit']],['Ah','C11'])
        trace=report['sessions']['matchB-turns-01']['Ac_replay_of_B_text']
        self.assertEqual([x['messages'] for x in trace],list(range(1,20,2))+[20]*4)
        self.assertEqual([x['first'] for x in trace[-4:]],[['assistant',i] for i in range(1,5)])
        self.assertEqual(trace[-1]['users'],list(range(5,15)))
        self.assertEqual(max(x['chars'] for x in trace),268)

    def test_same_id_timing(self):
        p=c.paired(c.unique(self.full),c.unique(self.po),c.IDS['s1'][1:])
        self.assertEqual((p['model_pairs'],p['same_asr'],p['same_text']),(5,5,5))
        self.assertEqual(p['matched_asr_hits']['voice_ms']['n'],4)
        self.assertEqual(p['matched_asr']['voice_ms']['median_right_minus_left'],-36.89)
        self.assertEqual(p['matched_asr_hits']['ttft_ms']['median_right_minus_left'],-6.59)
        self.assertEqual(c.paired(c.unique(self.data),{},c.IDS['s1'])['model_pairs'],0)

    def test_local_coverage_and_links(self):
        d=c.build(['B=matchB'])
        self.assertEqual(d['sessions']['s1']['arms']['B']['all']['n'],14)
        for g in c.GROUPS:
            turns=d['sessions'][g]['turns']
            self.assertEqual([x['id'] for x in turns],c.IDS[g])
            for arm in d['arms']:
                records=[t['arms'][arm] for t in turns if t['arms'][arm]]
                self.assertIn(len(c.unique(records)),(0,14))
        for path,line in re.findall(r'\]\(file://([^#)]+)(?:#L(\d+))?\)',c.render(d)):
            self.assertTrue(Path(path).is_file())
            if line:self.assertLessEqual(int(line),len(Path(path).read_text().splitlines()))

    def test_all_retrieved_archives(self):
        # Exercise every real candidate independently, including future complete warm blocks.
        for path in sorted(c.RUN.glob('*-turns*')):
            if not c.PATTERN.fullmatch(path.name) or not path.is_dir():continue
            arm=c.load(path/'invocation.json')['arm']
            if arm not in c.ARMS:continue
            with self.subTest(path=path):
                info,records=c.read_archive(path,arm)
                self.assertEqual(len(records),28 if path.name.endswith('-turns') else 14)
                if info['last_counter'] is not None:
                    self.assertEqual(sum(x.get('counter_delta') or 0 for x in records),info['last_counter'])


if __name__=='__main__':unittest.main()
