"""Check that the replay detects changed observations without modifying any evidence."""
from pathlib import Path as P
import unittest,json,copy
from audit import rerun,Inputs,Evidence

class TestReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder=P('runs/hint42-recovery')
        cls.rows=list(map(json.loads,(cls.folder/'recovery.jsonl').read_text().splitlines()))
        cls.refs=json.loads((cls.folder/'recovery_summary.json').read_bytes())['refs']
        cls.inputs=Inputs(Evidence())

    def replay(self,row):
        return rerun(self.folder,row,self.refs,self.inputs)

    def test_empty_queue(self):
        a=self.replay(self.rows[1]);self.assertEqual(a['cancelled_ms'],0);self.assertGreater(a['empty_before_cut_ms'],330)

    def test_false_pass(self):
        r=copy.deepcopy(self.rows[0]);r['passed']=False
        with self.assertRaises(AssertionError):self.replay(r)

    def test_changed_pcm_time(self):
        r=copy.deepcopy(self.rows[0]);r['timeline'][0]['begin_ms']+=1
        with self.assertRaises(AssertionError):self.replay(r)

    def test_changed_cut(self):
        r=copy.deepcopy(self.rows[0]);r['cut_ms']+=5
        with self.assertRaises(AssertionError):self.replay(r)

    def test_changed_hash(self):
        r=copy.deepcopy(self.rows[0]);r['input_hashes'][r['id']]='0'*64
        with self.assertRaises(AssertionError):self.replay(r)

    def test_echo(self):
        self.assertIsNone(self.replay(self.rows[-1])['cut_ms'])

if __name__=='__main__':unittest.main()
