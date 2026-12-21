"""Offline checks, including a synthetic long branch. Synthetic data never enter the report."""
import json
import os
import unittest
from unittest.mock import Mock, patch
import prompt_evidence as audit


class PromptEvidence(unittest.TestCase):
    def setUp(self):
        self.addCleanup(os.chdir, os.getcwd())
        self.env = patch.dict(os.environ)
        self.env.start()
        self.addCleanup(self.env.stop)
        os.chdir(audit.ROOT)

    def test_archives(self):
        report = audit.render()
        audit.validate_links(report)
        for line in ('口语 KUP | 24/24 | 20/20 | 3904 | 0 | 11→11',
                     '口语 KU | 14/24 | 10/20 | 4082 | 10 | 11→9',
                     '固定 KUP | 24/24 | 22/22 | 4293', '固定 KU | 17/24 | 15/22 | 4332',
                     '差分 KUP | 25/25 | 9/9 | 1272', '差分 KU | 20/25 | 4/9 | 1347',
                     '可见命中 4/9', '续轮 4/5', '复用 893 个 token'):
            self.assertIn(line, report)

    def test_damaged_spoken(self):
        plan = list(audit.spoken_diff.plan())
        for key,value in [('kv_hits',0),('kv_hit',False),('kv_cached_tokens',0),
                          ('kv_cached_tokens',133),('token_ids',[]),('last_sample',None)]:
            rows = audit.lines(audit.RUN/'spoken04KUP/spoken.jsonl')
            rows[7]['out'][key] = value
            with self.subTest(key=key,value=value),patch.object(audit,'lines',return_value=rows):
                with self.assertRaises(ValueError):
                    audit.spoken('KUP',plan)

    def test_token_only_difference(self):
        plan = list(audit.spoken_diff.plan())
        rows = audit.lines(audit.RUN/'spoken04KUP/spoken.jsonl')
        rows[7]['out']['token_ids'][0] += 1
        with patch.object(audit,'lines',return_value=rows):
            result = audit.spoken('KUP',plan)[3]
        self.assertEqual((result['changed'],result['changed_text']),(['MM2'],0))

    def test_long_missing_or_partial(self):
        fake = Mock()
        for present in (True,False):
            fake.exists.return_value = present
            fake.read_text.return_value = '{}\n'*83
            self.assertIn('未计入',audit.long_run(fake,False,[])[0])
            with self.assertRaises(ValueError):
                audit.long_run(fake,True,[])

    def test_long_synthetic_only(self):
        fake = Mock()
        fake.parent = audit.ROOT
        fake.as_uri.return_value = 'memory'
        data,count = [],0
        for case,cold in audit.long_kv.ordered(list(audit.long_kv.plan())):
            reason = 'reset' if cold else case['reason']
            hit = reason=='hit'
            count += int(hit)
            out = dict(kv_hits=count,kv_reason=reason,kv_hit=hit,kv_cached_tokens=10 if hit else 0,
                       prompt_tokens=100,text='示例',completion_tokens=1,token_ids=[1],last_sample=2)
            data.append(dict(case=case,cold=cold,out=out))
        with patch.object(audit,'read',return_value={'commands':[]}),patch.object(audit,'meta',return_value=(1,2)):
            for mismatch,n in ((False,42),(True,41)):
                data[22]['out']['last_sample'] += int(mismatch)
                fake.read_text.return_value = '\n'.join(json.dumps(x) for x in data)
                self.assertIn(f'{n}/42',audit.long_run(fake,True,[])[0])


if __name__=='__main__':
    unittest.main(verbosity=2)
