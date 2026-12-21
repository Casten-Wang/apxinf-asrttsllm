import unittest
from join import stage_times
from final47.clock import scored

class StageTest(unittest.TestCase):
    def setUp(self):
        self.a=dict(signed_file_ms=-228.37,input_tail_ms=0,reference_tail_ms=1199.94,observed=True,
                    actual=scored(-228.37, True),reference=scored(971.57,True))
        self.v=dict(timeline=[[-278.37,1,3840]],events=[[-588,{'type':'asr_final'}]])
    def test_tail(self):
        self.assertEqual(stage_times(self.a,'reference',self.v),(1199.94,-588,-278.37,-228.37))
        self.assertIsNone(stage_times(self.a,'actual',self.v))
    def test_absent(self):
        self.assertIsNone(stage_times(dict(actual=scored(None,False)),'actual',{}))
    def test_multi(self):
        self.v['timeline'].append([400,2,1000])
        self.assertRaises(AssertionError,stage_times,self.a,'reference',self.v)
        self.assertIsNone(stage_times(self.a,'actual',self.v))
    def test_mismatch(self):
        self.a['reference_tail_ms']+=2
        self.assertRaises(AssertionError,stage_times,self.a,'reference',self.v)
if __name__=='__main__':unittest.main()
