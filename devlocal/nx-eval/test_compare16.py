import contextlib,io,json,tempfile,unittest
from pathlib import Path as P
from unittest.mock import patch
import compare16 as cmp, experience16 as exp

class Cases(unittest.TestCase):
    def test_resource_failure(self):
        sig=cmp.matched.identity(P('runs/fitB03'),'B')
        ok=cmp.resources('refB-wire','B',sig)
        for k,v in [('min_available_MiB',2400),('peak_C',84),('extra_swap_MiB',32),('exit_ok',False),('safety_stop',True)]:
            with self.subTest(k=k),patch.object(cmp.matched,'summarize',return_value=dict(ok,**{k:v})), self.assertRaises(AssertionError):
                cmp.resources('refB-wire','B',sig)
        for wrong,arm in [(None,'B'),(sig,'C11')]:
            with self.assertRaises(AssertionError):cmp.resources('refB-wire',arm,wrong)
    def test_empty(self):
        self.assertEqual(exp.dist([None,''])['p95'],None)
        self.assertEqual(exp.dist([0,0])['p95'],0)
        self.assertEqual(exp.dist(range(1,21))['p95'],19)
        q=cmp.aggregate([{'min_available_MiB':2510,'peak_C':75,'extra_swap_MiB':0,'phases':{}}]);self.assertIsNone(q['mean_W']);self.assertIsNone(q['peak_W'])
    def test_no_missing_shard(self):
        with tempfile.TemporaryDirectory(dir='reports') as d,contextlib.redirect_stdout(io.StringIO()):
            dst=P(d)/'report'
            with self.assertRaises(FileNotFoundError):cmp.make('turns',['B:fitB03:absent_fixture'],dst)
            self.assertFalse(dst.exists())
    def test_audit(self):
        with tempfile.TemporaryDirectory(dir='reports') as d,contextlib.redirect_stdout(io.StringIO()):
            for name,n,passed in [('wire',10,10),('recovery',8,5)]:
                dst=P(d)/name
                info=cmp.make(name,['B:fitB03:refB'],dst,draws=0)['summary']['B']
                self.assertEqual((n,n,passed),tuple(info[k] for k in ('planned','valid','passed')))
                with self.assertRaises(FileExistsError):cmp.make(name,['B:fitB03:refB'],dst,draws=0)
    def test_measured(self):
        with contextlib.redirect_stdout(io.StringIO()):
            report=exp.analyze(P('reports/stage16fit'))
        self.assertEqual(report['arms']['Ah']['observed']['silence_ms_gt_1000'],1)
        self.assertIsNone(report['arms']['C11']['readback']['cer_pct'])
        self.assertEqual(report['pairs']['C11']['strict_model']['n'],1)
        self.assertEqual(report['pairs']['C11']['any_local']['n'],1)
        self.assertEqual(report['pairs']['C11']['eligible']['n'],3)
        group=exp.read(P('reports/first14'),[])['B']
        self.assertEqual(exp.describe(group)['main'],12)
        self.assertEqual(exp.describe(group)['strict']['n'],1)
