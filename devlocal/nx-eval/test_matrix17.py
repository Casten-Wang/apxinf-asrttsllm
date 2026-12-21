import contextlib,io,json,re,tempfile,unittest
from pathlib import Path as P
from urllib.parse import unquote,urlsplit
from unittest.mock import patch
import matrix17 as m

class Checks(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir='reports');self.addCleanup(tmp.cleanup)
        self.dir=P(tmp.name);self.out=self.dir/'summary';self.cfg=self.dir/'cfg.json'
    def run_config(self,plans,reads=(),audio=False):
        self.cfg.write_text(json.dumps({'scenarios':plans,'read':reads}))
        with contextlib.redirect_stdout(io.StringIO()):m.main(self.out,self.cfg,audio)
    def test_complete(self):
        self.run_config(m.cmp.LOAD(P('reports/evidence/matrix17a.json'))['scenarios'],audio=True)
        results=m.cmp.LOAD(self.out/'results.json');regular=results['common']['experience']['arms']['B']
        self.assertEqual([regular[k]['n'] for k in ['observed','strict']],[25,24])
        self.assertIsNone(regular['readback']['cer_pct'])
        self.assertEqual(regular['observed']['web_max_stall_ms_gt_300'],8)
        self.assertEqual(regular['observed']['web_sustained_ms']['median'],878.58)
        for k,n in [('recovery',5),('wire',10)]:self.assertEqual(results[k]['health']['B']['passed'],n)
        for f in (self.out/'index.md',self.out/'common/audio/replay.md'):
            links=re.findall(r'\]\((file://[^)]+)\)',f.read_text());self.assertTrue(links)
            for url in links:self.assertTrue(P(unquote(urlsplit(url).path)).exists(),url)
        for f,h in m.cmp.LOAD(self.out/'sha256.json').items():self.assertEqual(m.sha(P(f)),h)
        with self.assertRaises(FileExistsError):self.run_config({'wire':{'B':'refB'}})
    def test_unrelated_readback(self):
        self.assertEqual(m.readproof(P('runs/rbB25')),{'runs/refB-common'})
        with self.assertRaisesRegex(AssertionError,'unrelated readback'):self.run_config({'wire':{'B':'refB'}},['rbB25'])
    def test_bad_plan(self):
        for plan in [{},{'bad':{'B':'refB'}},{'wire':{'A':'refB'}},{'wire':{}}]:
            with self.assertRaises(AssertionError):self.run_config(plan)
    def test_missing_shards(self):
        with self.assertRaises(FileNotFoundError):self.run_config({'turns':{'B':'unknown_shards'}})
    def test_mismatched_script(self):
        with patch.object(m,'sha',return_value='0'*64),self.assertRaises(AssertionError):m.readproof(P('runs/rbB25'))
    def test_mismatched_guard(self):
        with self.assertRaisesRegex(AssertionError,'guard.py'):self.run_config({'controls':{'B':'refB'}})
