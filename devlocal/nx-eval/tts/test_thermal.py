import contextlib,io,json,unittest,tempfile
from pathlib import Path
from unittest.mock import patch,Mock
import thermal as th

class Simulated:
    _tts_inflight=0
    async def _tts_stream_clause(self,text,epoch,idx,meta):
        yield b'\0\1'*4800

class TestThermal(unittest.TestCase):
    def test_heat(self):
        temp=Mock();temp.read_text.side_effect=['82000','79000','75800','84000','0']
        log=io.StringIO();wait=Mock();p=th.Pacing(log,temp,wait=wait);p.before()
        self.assertEqual(wait.call_count,2);self.assertEqual(json.loads(log.getvalue())['start_mC'],75800)
        for _ in range(2):
            with self.assertRaises(RuntimeError):p.before()
        self.assertEqual(p.count,1)
    def test_request_order(self):
        for mode in ('dev','holdout','direct'):
            with self.subTest(mode),tempfile.TemporaryDirectory() as d,contextlib.redirect_stdout(io.StringIO()):
                root=Path(d);pace=Mock();texts,refs=th.clause_eval.corpus('holdout' if mode=='direct' else mode)
                async def fake(m):await th.clause_eval.run(Simulated(),root,m)
                with patch.object(th.clause_eval,'main',fake),patch.object(th.heldout.probe,'request',return_value=([b'\0\1'*4800],[30],40)):
                    self.assertEqual(th.run(mode,root,pace),0)
                out=json.loads((root/'results.json').read_text());self.assertEqual(list(out['texts'].items()),list(texts.items()))
                self.assertEqual([r['key'] for r in out['rows']],list(texts))
                self.assertEqual(pace.before.call_count,len(texts))
                if mode=='direct':self.assertTrue(all(r['total_ms']==40 for r in out['rows']))
if __name__=='__main__':unittest.main()
