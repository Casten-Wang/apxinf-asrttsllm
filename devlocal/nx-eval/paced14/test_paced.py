import unittest,asyncio,types,tempfile,json
from pathlib import Path as P
from paced14.voice import run
class Tests(unittest.IsolatedAsyncioTestCase):
    async def test_guard(self):
        with tempfile.TemporaryDirectory(dir='paced14') as d:
            out=P(d);(out/'memory.tsv').write_text('head\n0 4000000 7654321\n');sensor=out/'sensor';sensor.write_text('74000')
            calls=[]
            async def turn(ws,c,tag,eos):calls.append((ws,c['id'],tag,eos))
            ws=object()
            async def main():
                for i in range(2):await client.turn(ws,{'id':str(i)},str(i)+'_turn',bool(i))
            client=types.SimpleNamespace(main=main,turn=turn,out=out)
            for reserve in [(2400*1024,7654321),(3000000,7654321-32768)]:
                with self.assertRaises(RuntimeError):await run(client,sensor,lambda:reserve)
                self.assertIs(client.turn,turn)
            sensor.write_text('84500')
            with self.assertRaises(RuntimeError):await run(client,sensor,lambda:(3000000,7654321))
            self.assertEqual(calls,[]);sensor.write_text('75500')
            await run(client,sensor,lambda:(3000000,7654321))
            self.assertEqual(calls,[(ws,'0','0_turn',False),(ws,'1','1_turn',True)])
            self.assertEqual([json.loads(s)['tag'] for s in (out/'starts.jsonl').read_text().splitlines()],['0_turn','1_turn'])
            self.assertIs(client.turn,turn)
