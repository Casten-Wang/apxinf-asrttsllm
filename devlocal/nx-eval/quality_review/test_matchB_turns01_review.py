import copy
import json
from pathlib import Path
import tempfile
import unittest
from quality_review import matchB_turns01_review as review
from quality_review import semantic_audit as sa


class ReviewTests(unittest.TestCase):
    def test_frozen_source_and_separate_notes(self):
        archive=sa.HERE/(review.STEM+'.json')
        data=json.loads(archive.read_text())
        self.assertEqual(review.review(data),(sa.HERE/'matchB_turns01_review.md').read_text())
        self.assertEqual(data,json.loads(archive.read_text()))
        rows=data['rows'][4:]
        self.assertEqual(sum(r['alias_pass'] for r in rows),9)
        self.assertEqual(sum(r['context_pass'] for r in rows),0)
        for key,val in [('source_voice_sha256','changed'),('context_pass',True),('source','different')]:
            bad=copy.deepcopy(data)
            bad['rows'][3][key]=val
            with self.assertRaises(ValueError): review.review(bad)

    def test_paced14_prefix_and_exact_names(self):
        catalog={r['id']:r for r in json.loads((sa.ROOT/'catalog.json').read_text())}
        plans,expand=sa.vr.selections(catalog)
        with tempfile.TemporaryDirectory(dir=sa.HERE) as d:
            root=Path(d)/'runs'
            for part in sa.PARTS:
                path=root/('warm14B-'+part)
                path.mkdir(parents=True)
                (path/'voice.jsonl').touch()
                self.assertEqual(list(sa.discover(path.name,root,plans,catalog)),[(path,None,plans[part],[])])
                command='paced14/voice.py '+' '.join(plans[part])
                self.assertEqual(sa.vr.single_plan([command],'voice',expand),plans[part])
            paths=list(sa.discover('warm14B',root,plans,catalog))
            self.assertEqual([len(e) for _,_,e,_ in paths],[25,28,44,8])


if __name__=='__main__': unittest.main()
