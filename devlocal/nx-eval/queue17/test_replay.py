import unittest,numpy as np
from queue17.replay import simulate
class Verify(unittest.TestCase):
    def test_hold(self):
        t=[[0,1,4800],[150,1,4800],[240,1,4800]];x=np.arange(30)
        a,b=[simulate(t,x,d) for d in (0,30)]
        self.assertEqual((a['total'],a['required_extra'],a['onset'],a['end']),(50,30,20,370))
        self.assertEqual((b['total'],b['required_extra'],b['onset'],b['end']),(0,30,50,350))
    def test_prefix(self):
        x=np.array([0,1,2,5,6]);t=[[0,1,480],[200,1,4800]]
        self.assertEqual(simulate(t,x,0)['onset'],220)
        self.assertEqual(simulate(t,x,180)['onset'],200)
    def test_inactive(self):
        self.assertEqual(simulate([[0,1,4800],[150,1,4800]],np.arange(9),0)['total'],0)
    def test_epoch(self):
        with self.assertRaises(ValueError):simulate([[0,1,4800],[150,2,4800]],np.arange(20),0)
