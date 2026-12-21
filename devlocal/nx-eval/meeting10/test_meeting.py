import asyncio,contextlib,io,json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch
from meeting10 import meeting_probe as probe
import matched,voice_report

class TestMeeting(unittest.TestCase):
    def test_temperature(self):
        sensor=Mock();sensor.read_text.side_effect=['79000','75800','84000','9000','70000']
        wait=AsyncMock(); clock=Mock(side_effect=[0,0,.5])
        self.assertEqual(asyncio.run(probe.cooled(sensor,clock,wait)),(.5,75800))
        wait.assert_awaited_once_with(.5)
        for start in [0,0,91]:
            with self.assertRaises(RuntimeError):asyncio.run(probe.cooled(sensor,Mock(side_effect=[0,start])))
    def test_checksum(self):
        with patch.object(Path,'read_bytes',return_value=b'wrong'),self.assertRaises(AssertionError):probe.cases()
    def test_sequence(self):
        cases=probe.cases();ids=[x['id'] for x in cases];cmd='meeting10/meeting_probe.py '+' '.join(ids)
        catalog=json.loads(Path('catalog.json').read_text())+cases
        _,expand=voice_report.selections({r['id']:r for r in catalog})
        self.assertEqual(voice_report.single_plan([cmd],'voice',expand),ids)
        self.assertIsNone(voice_report.single_plan([cmd.replace('meeting10','other')],'voice',expand))
        self.assertIsNone(voice_report.single_plan([cmd],'wire',expand))
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,RUN_DIR=tmp),patch.dict(sys.modules,{'websockets':Mock(),'soundfile':Mock()}),patch.object(sys,'argv',[cmd.split()[0],*ids]):
            sys.modules.pop('voice',None)
            import voice
            self.assertEqual(Path(voice.__file__).resolve(),probe.ROOT/'voice.py')
            (voice.out/'invocation.json').write_text('{"parts":"all"}')
            ws=[AsyncMock() for _ in cases]
            for x in ws:x.recv.return_value='{"type":"ready"}'
            orig=voice.websockets.connect=AsyncMock(side_effect=ws)
            async def fake(sock,c,tag,eos):
                self.assertIs(ws[ids.index(c['id'])],sock);self.assertFalse(eos)
                return dict(c,reply='ok',error=None)
            with patch.object(voice,'turn',fake),patch.object(probe,'cooled',AsyncMock(return_value=(0,72000))),contextlib.redirect_stdout(io.StringIO()):probe.guard_clients(cases)
            self.assertIs(voice.websockets.connect,orig);self.assertEqual(orig.await_count,9)
            for x in ws:x.close.assert_awaited_once()
            self.assertEqual(len((voice.out/'starts.jsonl').read_text().splitlines()),9)
            self.assertEqual([json.loads(x)['id'] for x in (voice.out/'voice.jsonl').read_text().splitlines()],ids)
            self.assertTrue(set(ids).isdisjoint(voice.byid))
    def test_sig(self):
        self.assertNotIn('meeting_probe.py',[Path(x).name for x in matched.identity(Path('runs/fitB03'),'B')[1]])
