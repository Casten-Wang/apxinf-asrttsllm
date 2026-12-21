"""Regression checks for collection integrity. No board or network."""
import hashlib,json,unittest
from pathlib import Path
from matched import validate_rows,batches,voice_report

catalog={x['id']:x for x in json.loads(Path('catalog.json').read_text())}

def load(label):
    return list(map(json.loads,Path('runs',label,'voice.jsonl').read_text().splitlines()))

class Coverage(unittest.TestCase):
    def test_controls(self):
        rows=load('refB-controls');cmd=next(batches(['controls']))[2]
        self.assertEqual(validate_rows(cmd,rows,catalog),8)
        for change in ({'eos':False},{'sha256':'x'},{'ref':'changed'},{'tag':rows[1]['tag']}):
            with self.assertRaises((ValueError,AssertionError)):
                validate_rows(cmd,[dict(rows[0],**change)]+rows[1:],catalog)
    def test_common(self):
        rows=load('refB-common');cmd='voice.py base'
        self.assertEqual(validate_rows(cmd,rows,catalog),25)
        for bad in (rows[1:],rows[::-1],rows[1:]+[rows[1]],rows+[rows[1]]):
            with self.assertRaises(ValueError):validate_rows(cmd,bad,catalog)
    def test_inject(self):
        rows=[x for x in load('devJ') if x['group']=='interrupt']
        self.assertEqual(validate_rows('voice.py interrupt',rows,catalog),10)
        rows[0]['inject_sha256']='wrong'
        with self.assertRaises(AssertionError):validate_rows('voice.py interrupt',rows,catalog)
    def test_recovery_injection(self):
        rows=list(map(json.loads,Path('runs/refB-recovery/recovery.jsonl').read_text().splitlines()))
        self.assertEqual(validate_rows('recovery.py',rows,catalog),8)
        for r in rows:
            h=r['input_hashes']; original=h['injection']
            h['injection']='f'*64
            with self.assertRaises(AssertionError):validate_rows('recovery.py',rows,catalog)
            h['injection']=original
    def test_suites(self):
        plan,_=voice_report.selections(catalog)
        seq=list(batches(voice_report.PARTS+['extra']))
        self.assertEqual((len(seq),sum(n for p,s,c,n in seq)),(38,235))
        for p,s,cmd,n in seq:
            if p=='wire':
                rows=[]
                for k in plan[p]:
                    name=None if k=='silence' else ('w04_story' if k=='reset_active' else 'n02_short_command')
                    rows.append(dict(case=k,source=name,input_sha256=catalog[name]['sha256'] if name else hashlib.sha256(bytes(40960)).hexdigest()))
            elif p=='recovery':
                rows=[dict(id=k,input_hashes={i:catalog[i]['sha256'] for i in ['w00_weather','w04_story',k] if i!='echo'}) for k in plan[p]]
            else:
                keys=cmd.split()[1:] if p!='barge' else plan[p]
                rows=[dict(catalog[k.split(':')[-1]],tag=k,eos=k.startswith('eos:')) for k in keys]
            self.assertEqual(validate_rows(cmd,rows,catalog),n)
if __name__=='__main__':unittest.main()
