import csv,json,shutil,tempfile,unittest
from pathlib import Path as P
from listening14 import collect,sha
class Receipt(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir='reports');self.addCleanup(tmp.cleanup);self.d=P(tmp.name)
        self.a=json.loads(P('runs/rbCap06/readback.jsonl').read_text().splitlines()[0]);src=P(self.a['run']);self.p=self.d/src.name;self.p.mkdir()
        with P('reports/cap09/rows.csv').open(encoding='utf-8-sig') as f:self.r=next(x for x in csv.DictReader(f) if P(x['source_path'])==src and x['tag']==self.a['tag'])
        self.v=json.loads((src/'voice.jsonl').read_text().splitlines()[0]);self.r.update(source_path=str(self.p),pcm_sha256='')
    def check(self):
        raw=json.dumps(self.v).encode();(self.p/'voice.jsonl').write_bytes(raw);self.r['source_voice_sha256']=sha(raw)
        (self.d/'readback.jsonl').write_text(json.dumps(self.a))
        with (self.d/'rows.csv').open('w') as f:w=csv.DictWriter(f,self.r);w.writeheader();w.writerow(self.r)
        r=collect(self.d/'rows.csv',[self.d])[0][0];self.assertIsNone(r['heard']);self.assertFalse(r['observed']);return r['readback']
    def test_no_audio(self):
        self.a.pop('pcm_sha256');self.a['status']='no_output'
        with self.assertRaises(AssertionError):self.check()
        self.v['timeline']=[];self.assertEqual(self.check(),'no_output')
        self.a['status']='ok'
        with self.assertRaises(AssertionError):self.check()
    def test_mixed(self):
        src=P(self.a['file']);shutil.copy(src,self.p/src.name);self.assertEqual(self.check(),'unscored_audio')
        self.v['multi_epoch']=True;self.assertEqual(self.check(),'excluded')
        self.a['pcm_sha256']='wrong'
        with self.assertRaises(AssertionError):self.check()
