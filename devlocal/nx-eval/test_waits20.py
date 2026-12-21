import unittest, json,copy
from pathlib import Path as P
from waits20 import audit,detail,partition,read,combine,digest

class WaitChecks(unittest.TestCase):
    path=P('reports/matrix17a/common')
    def test_archive(self):
        obj=audit(self.path)['B']
        self.assertEqual(json.loads(json.dumps(obj,allow_nan=False)),json.loads(P('reports/waits20b/waits.json').read_text())['common']['B'])
        self.assertEqual(obj['all']['events'],{'retry':9,'after_cut':2})
        self.assertEqual(obj['all']['n'],25)
        self.assertEqual(obj['strict']['n'],24)
        self.assertEqual(obj['all']['long_turns'],8)
        self.assertEqual(obj['all']['first_retry'],2)
        self.assertEqual(obj['local'],{'n':0})
        for r in obj['rows']:
            self.assertAlmostEqual(sum(r['wait']),r['onset'])
    def test_provenance(self):
        row=read(self.path,[])['B'][1];q=json.loads((self.path/'queue.json').read_text())['B']['rows'][1]
        for k,v in [('id','bad'),('source_line','1'),('source_voice_sha256','bad'),('pcm_sha256','0'),('asr_final_ms','0'),('web_quiet_ms','0')]:
            with self.subTest(field=k),self.assertRaises(AssertionError):detail(dict(row,**{k:v}),q)
        broken=copy.deepcopy(q);broken['runs']['0']['gaps'][-1][1]+=42
        with self.assertRaises(AssertionError):detail(row,broken)
    def test_no_clipping(self):
        self.assertEqual(partition(-500,-100,60),[-500,400,160])
        self.assertEqual(combine([]),{'n':0})
    def test_pins(self):
        for p,h in json.loads(P('reports/waits20b/checksums.json').read_text()).items():self.assertEqual(digest(P(p)),h)

if __name__=='__main__':unittest.main()
