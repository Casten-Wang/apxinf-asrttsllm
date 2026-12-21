import unittest,sys
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from final48.early import replay
from final47.clock import scored,plus
class Early(unittest.TestCase):
    def test_cancel(self):
        d=b'\x00\x08'*720
        for stop,expected in [(None,-60),(-30,-60),(-30.01,None),(-90,None)]:
            with self.subTest(stop=stop): self.assertEqual(replay(d,[(-80,1,1440)],stop)['onset'],expected)
    def test_gap(self):
        d=b'\x00\x08'*720
        self.assertIsNone(replay(d,[(-80,1,1200),(0,1,240)],None)['onset'])
        self.assertIsNone(replay(bytes(len(d)),[(-80,1,1440)],None)['onset'])
        self.assertEqual(replay(d,[(-80,1,1200),(-35,1,240)],None)['onset'],-60)
    def test_timing(self):
        for signed,expected in [(-60,30),(-90,0),(-120,None),(30,120),(None,None)]:
            item=scored(plus(signed,90),True)
            self.assertEqual(item['ms'],expected);self.assertEqual(item['joint350'],expected is not None)
        self.assertFalse(scored(12,False)['joint1000'])
if __name__=='__main__':unittest.main()
