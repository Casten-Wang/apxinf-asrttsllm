"""Offline direct-worker fixtures. The real probe request is replaced, no services."""
import contextlib
import csv
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import direct as d
import thermal


def tone(ms):
    return b'\x00\x08'*(ms*24)


class Direct(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=d.base.HERE)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def fake(self,name='B',faults=None,delay=0):
        root = self.root/name
        root.mkdir()
        (root/'invocation.json').write_text(json.dumps(dict(commands=['tts/thermal.py direct'])))
        faults = faults or {}
        logs, thermal_log = [], []
        class Pace:
            def before(self):
                i = len(thermal_log)+1
                if faults.get(i)=='stop':
                    raise RuntimeError('simulated thermal stop')
                thermal_log.append(dict(index=i, before_mC=76000,start_mC=75000,wait_s=10.))
        def request(port,text):
            i = len(thermal_log)
            fault = faults.get(i)
            if fault=='fail':
                raise EOFError('simulated disconnect')
            if fault=='stall':
                packets,t,total = [tone(10),tone(150)],[90,510],550
            elif fault=='silent':
                packets,t,total = [bytes(len(tone(120)))],[90],130
            elif fault=='short':
                packets,t,total = [tone(20)],[90],130
            elif i%2:
                packets,t,total = [tone(50),tone(150)],[90,110],140
            else:
                packets,t,total = [tone(100)],[90],120
            logs.append(f'[q3tts] text={text[:24]!r} chunks={len(packets)} ok complete={fault!="cut"}')
            return packets,[v+delay for v in t],total+delay
        with patch.object(d.heldout.probe,'request',request),contextlib.redirect_stdout(io.StringIO()):
            if 'stop' in faults.values():
                with self.assertRaisesRegex(RuntimeError,'simulated thermal stop'):
                    thermal.run('direct',root,Pace())
            else:
                thermal.run('direct',root,Pace())
        (root/'tts.log').write_text('\n'.join(logs))
        (root/'thermal.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in thermal_log))
        refs=json.loads((root/'references.json').read_bytes())
        items=list(d.base.decoder.tts_items(root))
        for item in items:
            d.base.decoder.process(item,dry_run=True)
            if item['status']=='dry_run':
                text = refs[item['group']]
                item.update(status='ok',heard=text)
                item['chunks'][0].update(text=text,stopped_reason='eos')
        return root,items

    def report(self,roots,items):
        path=self.root/'readback.jsonl'
        path.write_text(''.join(json.dumps(r)+'\n' for r in items))
        return d.audit(roots,[path])

    def test_paired_weighted_and_exports(self):
        a,x=self.fake('A')
        b,y=self.fake(delay=20)
        result=self.report([a,b],x+y)
        s=result['runs']['A']
        self.assertEqual(s['worker_complete'],48)
        self.assertEqual(s['spoken']['full_cer'],0)
        self.assertGreater(s['literal']['full_cer'],0)
        self.assertEqual(s['eligible'],48)
        self.assertEqual(s['timing']['raw_sustained_ms']['p50'],90)
        self.assertEqual(s['weighted']['rtf'],260/300)
        self.assertEqual(s['after_first']['rtf'],50/150)
        self.assertEqual(s['after_first']['n'],24)
        self.assertEqual(result['sources']['A']['pacing']['wait_s'],480.)
        p=result['pairs'][0]
        self.assertEqual(p['delta']['raw_sustained_ms']['p50'],20)
        self.assertEqual(p['after_first']['delta'],0)
        self.assertAlmostEqual(p['weighted']['delta'],40/300)
        self.assertEqual(p['same'],48)
        self.assertEqual(len(result['groups']['A']),8)
        out=self.root/'export'
        d.save(result,out)
        with self.assertRaises(FileExistsError):d.save(result,out)
        for name,n in [('review',96),('summary',2),('groups',16),('pairs',1),('pair_rows',48),('rows',96)]:
            with (out/(name+'.csv')).open(encoding='utf-8-sig') as fp:
                self.assertEqual(len(list(csv.DictReader(fp))),n)
        self.assertEqual(json.loads((out/'direct.json').read_text())['scope'],'heldout_direct')
        width=None
        for line in (out/'direct.md').read_text().splitlines():
            if line.startswith('|'):
                width=width or line.count('|')
                self.assertEqual(width,line.count('|'))
            else:
                width=None

    def test_active_stall_and_missing(self):
        root,items=self.fake(faults={1:'stall',2:'silent',3:'fail',4:'cut',5:'short',6:'stop'})
        result=self.report([root],items)
        r=result['rows'][0]
        s=result['runs']['B']
        self.assertEqual((s['attempted'],s['failed'],s['started'],s['unattempted']),(6,1,1,42))
        self.assertEqual((s['eligible'],s['stall_denominator'],s['stall_rows300']),(1,3,1))
        self.assertEqual(s['worker_incomplete'],1)
        self.assertEqual(s['failed_or_invalid'],4)
        self.assertEqual(s['incomplete_ledger'],43)
        self.assertEqual(r['raw_underrun_ms'],410)
        self.assertEqual(r['raw_sustained_ms'],510)
        self.assertEqual(r['raw_sustained5_ms'],510)
        self.assertEqual(s['basis']['silent_deletion'],1)
        self.assertIsNone(s['spoken']['full_cer'])
        self.assertIn('simulated disconnect',d.markdown(result))

    def test_coverage_and_unknown_eos(self):
        root,_=self.fake('hold03B',{3:'stop'})
        with self.assertRaisesRegex(ValueError,'coverage-only'):d.audit([root])
        result=d.audit([root],coverage=True)
        self.assertEqual(result['runs']['hold03B']['valid'],2)
        self.assertNotIn('weighted',result['runs']['hold03B'])
        self.assertNotIn('spoken',result['rows'][0])
        self.assertNotIn('首响',d.markdown(result))
        self.assertNotIn('首个持续音毫秒',next(d.review_rows(result)))
        other,_=self.fake('test')
        (other/'tts.log').unlink()
        s=d.audit([other])['runs']['test']
        self.assertEqual(s['worker_unknown'],48)
        self.assertEqual(s['eos_weighted']['n'],0)
        self.assertEqual(s['rb_status']['missing'],48)
        self.assertIsNone(s['spoken']['full_cer'])

    def test_corruption_and_ledger(self):
        root,items=self.fake()
        Path(items[1]['file']).write_bytes(b'odd')
        items[2]['chunks'][0]['asr_input_sha256']='bad'
        items[3]['chunks'][0]['stopped_reason']='limit'
        items[4]['heard']=items[4]['chunks'][0]['text']=''
        f=root/'results.json'
        data=json.loads(f.read_bytes())
        data['rows'][0]['total_ms']=1
        f.write_text(json.dumps(data))
        result=self.report([root],items)
        s=result['runs']['B']
        self.assertEqual(s['invalid'],2)
        self.assertEqual(s['rb_status']['mismatch'],3)
        self.assertEqual(s['rb_status']['non_eos'],1)
        self.assertEqual(s['basis']['blank_asr_deletion'],1)
        self.assertEqual(s['spoken']['n'],44)
        data['attempts'].reverse()
        f.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError,'Attempt ledger'):d.audit([root])

    def test_thermal_guard_and_plan(self):
        root,_=self.fake()
        t=root/'thermal.jsonl'
        t.write_text(t.read_text().replace('"index": 1,','"index": 9,'))
        with self.assertRaisesRegex(ValueError,'控温'):d.audit([root])
        t.unlink()
        self.assertTrue(any('缺少预先控温' in n for n in d.audit([root])['notes']))
        (root/'plan.json').write_text('{}')
        with self.assertRaisesRegex(ValueError,'Holdout inputs'):d.audit([root])


if __name__=='__main__':
    unittest.main()
