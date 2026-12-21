import unittest
from prebuffer import split,replay

class Timing(unittest.TestCase):
    def setUp(self):
        self.record=[[1000,1,14640],[1150,1,7680]]
    def play(self,t):return replay(t,list(range(3,44)),22320)
    def test_original(self):
        v=self.play(self.record);self.assertEqual((v['onset'],v['total']),(1050,0))
    def test_immediate(self):
        v=self.play(split(self.record,160,65,0));self.assertEqual((v['onset'],v['early'],v['worst']),(890,95,95))
    def test_exact_boundary(self):
        v=self.play(split(self.record,85,65,0));self.assertEqual((v['onset'],v['total']),(965,0))
    def test_wait_exhausted(self):
        self.assertEqual(self.play(split(self.record,25,65,200)),self.play(self.record))
    def test_incomplete_third_window(self):
        self.assertEqual(self.play(split(self.record,140,55,0))['onset'],1025)
    def test_invalid_samples(self):
        with self.assertRaises(AssertionError):self.play([[1000,1,22000]])
    def test_sparse(self):
        self.assertIsNone(replay(self.record,[2,8,15],22320)['onset'])
if __name__=='__main__':unittest.main()
