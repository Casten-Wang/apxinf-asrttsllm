import csv,json,unittest,tempfile,shutil,wave
from pathlib import Path as P
from listening14 import collect,classify,sha
from listen_playback import render
from matched import identity
class T(unittest.TestCase):
 def test_render(self):
    pcm=b'ab'*240+b'cd'*240
    for t,n in [(20,0),(40,0),(41,21),(240,220)]:
        self.assertEqual(render([(10,1,480),(t,1,480)],pcm)[0],bytes(30*48)+pcm[:480]+bytes(48*n)+pcm[480:])
    self.assertEqual(render([(-41,1,960)],pcm)[:2],(pcm,-504))
    for timeline in ([],[(0,1,480),(10,2,480)],[(0,1,10)],[(20,1,480),(10,1,480)]):
        with self.assertRaises(ValueError):render(timeline,pcm)
 def test_meta(self):
    for x in [[],[{}],[{'text':'a'}]]:self.assertEqual(classify(x,None),'unknown')
    for t,c in [('。','punctuation'),('数字三。','lexical'),('×','other')]:
        e=[dict(text=t,failed=True)];self.assertEqual(classify(e,1),c);self.assertEqual(classify(e,0),'unknown')
 def test_receipts(self):
    with tempfile.TemporaryDirectory(dir='paced14') as path:
        p=P(path);s=P('runs/fitB03');sig=identity(s,'B')
        for f in ('env.json','invocation.json'):shutil.copy(s/f,p/f)
        data=json.loads((s/'sha.json').read_text());key=next(k for k in data if k.endswith('/voice.py'));data[key.replace('/voice.py','/paced14/voice.py')]=sha(P('paced14/voice.py').read_bytes());(p/'sha.json').write_text(json.dumps(data));self.assertEqual(sig,identity(p,'B'))
        data[key]='0'*64;(p/'sha.json').write_text(json.dumps(data))
        with self.assertRaises(AssertionError):identity(p,'B')
 def test_missing(self):
    with tempfile.TemporaryDirectory(dir='paced14') as path:
        root=P(path);rb=P('runs/rbCap06/readback.jsonl');a=json.loads(rb.read_text().splitlines()[0]);s=P(a['run']);p=root/s.name;p.mkdir();shutil.copy(s/'voice.jsonl',p/'voice.jsonl');wav=P(a['file'])
        with P('reports/cap09/rows.csv').open(encoding='utf-8-sig') as f:r=next(v for v in csv.DictReader(f) if P(v['source_path'])==s and v['tag']==a['tag'])
        r['source_path']=str(p);table=root/'rows.csv'
        with table.open('w') as f:w=csv.DictWriter(f,r);w.writeheader();w.writerow(r)
        with self.assertRaises(FileNotFoundError):collect(table,[])
        shutil.copy(wav,p/wav.name);self.assertEqual(collect(table,[])[0][0]['readback'],'missing')
        a['excluded']=['test'];(root/rb.name).write_text(json.dumps(a));self.assertIsNone(collect(table,[root])[0][0]['heard'])
        a['pcm_sha256']='x';(root/rb.name).write_text(json.dumps(a))
        with self.assertRaises(AssertionError):collect(table,[root])
