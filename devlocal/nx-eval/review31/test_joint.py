import unittest, math
from joint import qualify, read, P

class TestJoint(unittest.TestCase):
    def setUp(self):
        self.row=dict(strict=True,observed=True,failed=0,tail=0,fault='none',reply='正常',web_max_stall_ms=300.,speech_to_sustained_ms=1000.)
    def test_threshold(self):
        self.assertEqual(qualify(self.row),'符合播放条件')
        self.assertEqual(qualify(dict(self.row,web_max_stall_ms=300.001)),'长断流')
    def test_missing(self):
        for key in ('web_max_stall_ms','speech_to_sustained_ms'):
            for v in (None, math.inf, math.nan, -1, True, '100'):
                self.assertEqual(qualify(dict(self.row,**{key:v})),'计时未知或提前输出')
    def test_flags(self):
        for k,v in dict(strict=False,observed=False,failed=1,tail=1,fault='unknown',reply='�').items():
            self.assertNotEqual(qualify(dict(self.row,**{k:v})),'符合播放条件')
    def test_real_dialogue(self):
        groups=read(P('reports/dialog32/turns'))
        for arm,counts in [('B',[0,7,8,8]),('C11',[0,10,17,21])]:
            self.assertEqual(len(groups[arm]),24)
            self.assertEqual([sum(r['within'][i] for r in groups[arm].values()) for i in range(4)],counts)
if __name__=='__main__':unittest.main()
