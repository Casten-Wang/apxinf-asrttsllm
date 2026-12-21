"""Synthetic fixtures only, using clause_eval.run and the offline ASR dry-run path."""
import asyncio
import contextlib
import csv
import io
import json
from pathlib import Path
import tempfile
import unittest
import wave
import audit as a


TONE = b'\x00\x08' * (24*120)


class Base:
    _tts_inflight = 0
    async def _tts_stream_clause(self, text, epoch, idx):
        yield TONE


class Robust(Base):
    def __init__(self, faults):
        self.faults = faults

    async def _tts_stream_clause(self, text, epoch, idx, meta):
        fault = self.faults.get(epoch)
        meta.update(attempts=3 if fault == 'retry' else 1, failed=fault=='empty',
                    tail_cut=fault=='cut', tts_text=text)
        if fault == 'transport':
            raise OSError('fixture connection lost')
        if fault == 'tiny':
            yield TONE[:48]
        elif fault != 'empty':
            yield bytes(len(TONE)) if fault=='silent' else TONE


class Audit(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=a.HERE)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def make(self, name='B', mode='dev', faults=None, assistant=True):
        root = self.root/name
        root.mkdir()
        gw = Robust(faults or {}) if assistant else Base()
        with contextlib.redirect_stdout(io.StringIO()):
            asyncio.run(a.clause_eval.run(gw, root, mode))
        refs = json.loads((root/'references.json').read_bytes())
        records = list(a.decoder.tts_items(root))
        for item in records:
            a.decoder.process(item, dry_run=True)
            if item['status']=='dry_run':
                text=refs[item['group']]
                item.update(status='ok',heard=text)
                item['chunks'][0].update(text=text,stopped_reason='eos')
        return root, records

    def check(self, roots, items=()):
        rb = self.root/'readback.jsonl'
        rb.write_text(''.join(json.dumps(r)+'\n' for r in items))
        return a.audit(roots,None,[rb] if items else [])

    def test_boundaries(self):
        # A single active 10 ms transient before a very late second packet
        # must not count as sustained speech at the first packet time.
        for sizes, times in [([240,2640],[80,490]),([125,115,2640],[80,98,102]),
                             ([240,240,2400],[40,50,61]),([240,240,2400],[40,71,80])]:
            rec = dict(arrivals_ms=times,packet_samples=sizes)
            x=a.np.frombuffer(TONE,'<i2')
            with wave.open(str(self.root/'sample.wav'),'wb') as w:
                w.setparams((1,2,24000,0,'NONE','not compressed'))
                w.writeframes(TONE)
            for delay in (0,20):
                timeline=[[t,1,n*2] for t,n in zip(times,sizes)]
                expected=a.playout.calculate(self.root,dict(tag='sample',timeline=timeline),delay)
                result=a.scheduled(x,rec,delay)
                for k in ('voice_ms','sustained_ms','end_ms','underrun_ms','all_stall_ms','max_stall_ms',
                          'quiet_ms','stalls_100','stalls_300'):
                    self.assertAlmostEqual(expected['web_'+k],result[k])
                if times[-1]==490:
                    self.assertEqual(result['sustained_ms'],490+delay)
                    self.assertEqual(result['sustained5_ms'],490+delay)
                    self.assertEqual(result['stalls_300'],1)
        x=a.np.frombuffer(bytes(120*2)+TONE,'<i2')
        rec=dict(arrivals_ms=[99],packet_samples=[len(x)])
        self.assertEqual(a.scheduled(x,rec,0)['sustained5_ms'],104)
        self.assertEqual(a.scheduled(x,rec,20)['sustained5_ms'],124)

    def test_unknown_metadata_and_pair(self):
        legacy, x = self.make('A',assistant=False)
        arm, y = self.make(faults={1:'cut',2:'retry',3:'silent',4:'empty',5:'transport'})
        result=self.check([legacy,arm],x+y)
        old,new = result['runs'].values()
        self.assertEqual(old['status'],{'unknown_meta':24})
        for key in ('tail_cut','failed','retries'):
            self.assertEqual(old['events'][key]['n'],0)
        self.assertEqual(new['events']['retries'],dict(n=24,positive=1,total=2))
        self.assertEqual(new['events']['tail_cut']['positive'],1)
        self.assertEqual(new['rb_status']['error'],2)
        self.assertEqual(new['spoken']['n'],24)
        self.assertEqual(new['eligible'],20)
        self.assertEqual(new['events']['silent']['positive'],3)
        self.assertEqual(result['pairs'][0]['eligible'],20)
        self.assertEqual(result['pairs'][0]['spoken']['n'],24)
        self.assertEqual(result['pairs'][0]['same'],21)
        self.assertTrue(any('疑似误识别' in f for f in result['rows'][26]['flags']))
        self.assertIsNone(result['pair_rows'][0]['raw_sustained_ms'])
        self.assertIn('empty or unaligned PCM',a.markdown(result))
        self.assertGreater(new['spoken']['full_cer'],0)
        self.assertEqual(new['spoken']['deletions'],sum(len(a.rb.norm(r['ref'])) for r in y[2:5]))
        self.assertEqual(new['spoken']['full_cer'],new['spoken']['deletions']/new['spoken']['planned_chars'])

    def test_literal_and_spoken(self):
        root,items=self.make(mode='holdout')
        report=self.check([root],items)
        s=report['runs']['B']
        self.assertEqual(s['expected'],48)
        self.assertEqual(s['spoken']['full_cer'],0)
        self.assertGreater(s['literal']['full_cer'],0)
        self.assertEqual(report['holdout_pin'],a.heldout.PIN)
        self.assertEqual(len(report['groups']['B']),8)
        ref=root/'references.json'
        refs=json.loads(ref.read_bytes())
        refs[next(iter(refs))]='改写过的读法'
        ref.write_text(json.dumps(refs))
        with self.assertRaises(ValueError): self.check([root],items)

    def test_untrusted_and_blank_asr(self):
        root, items=self.make()
        items[0].update(status='error',error='mock ASR outage')
        items[1]['chunks'][0]['asr_input_sha256']='forged'
        items[2]['chunks'][0]['stopped_reason']='limit'
        items[3]['pcm_sha256']='wrong'
        items[4]['ref']='wrong'
        items[5]['heard']=items[5]['chunks'][0]['text']=''
        items[6]['chunks'][0]['end_sample']-=1
        items[7]['chunks'][0]['text']='not equal'
        items[8]['chunks'][0]['text']=None
        items[9]['score']={'edits':9}
        report=self.check([root],items[:-1]+[items[-2]])
        s=report['runs']['B']
        self.assertEqual(s['rb_status'],dict(error=1,mismatch=6,non_eos=1,ok=14,ambiguous=1,missing=1))
        self.assertIsNone(s['spoken']['full_cer'])
        self.assertEqual(s['spoken']['edits'],len(a.rb.norm(items[5]['ref'])))
        self.assertEqual(s['basis']['blank_asr_deletion'],1)
        self.assertIn('mock ASR outage',a.markdown(report))
        self.assertIn('回读附带评分不符',a.markdown(report))

    def test_invalid_and_partial(self):
        root,items=self.make()
        src=root/'results.json'
        data=json.loads(src.read_bytes())
        rows=data['rows']
        Path(items[0]['file']).write_bytes(TONE[:-2])
        rows[1]['packet_samples'][0]-=1
        rows[2]['total_ms']=-1
        rows[3]['active_ms']=0
        rows[4]['first_ms']+=20
        rows[5]['sha256']='bad'
        Path(items[6]['file']).unlink()
        rows[-1]=rows[-2]
        src.write_text(json.dumps(data))
        result=self.check([root, self.root/'absent'],items)
        s=result['runs']['B']
        self.assertEqual(s['valid'],15)
        self.assertEqual(s['status']['duplicate'],1)
        self.assertEqual(s['status']['missing'],1)
        self.assertEqual(result['runs']['absent']['valid'],0)
        self.assertEqual(result['pairs'][0]['eligible'],0)
        self.assertEqual(result['pairs'][0]['spoken']['n'],0)
        self.assertIsNone(result['pairs'][0]['spoken']['delta'])
        self.assertIsNone(s['spoken']['full_cer'])
        data['scope']='direct'
        src.write_text(json.dumps(data))
        with self.assertRaises(ValueError): self.check([root])

    def test_tiny_and_inconsistent_empty(self):
        root,items=self.make(faults={1:'tiny',2:'empty'})
        src=root/'results.json'
        data=json.loads(src.read_bytes())
        data['rows'][1]['max_gap_ms']=9
        src.write_text(json.dumps(data))
        result=self.check([root],items)
        first,second=result['rows'][:2]
        self.assertIsNone(first['silent'])
        self.assertEqual(first['score_basis'],'unknown')
        self.assertEqual(second['status'],'invalid')
        self.assertEqual(second['score_basis'],'unknown')
        self.assertIsNone(result['runs']['B']['literal']['full_cer'])

    def test_source_changed_during_audit(self):
        root,items=self.make()
        src=root/'results.json'
        original=a.inspect
        def mutate(*args):
            rows=original(*args)
            src.write_bytes(src.read_bytes()+b' ')
            return rows
        with a.patch.object(a,'inspect',mutate):
            with self.assertRaisesRegex(ValueError,'审计期间输入记录变化'):
                self.check([root],items)

    def test_optional_and_exports(self):
        roots=[self.make(name)[0] for name in ('A','B','Z')]
        result=self.check(roots)
        self.assertEqual(len(result['pairs']),3)
        for s in result['runs'].values():
            self.assertIsNone(s['spoken']['full_cer'])
            self.assertIsNone(s['literal']['observed_cer'])
            self.assertEqual(s['rb_status'],{'missing':24})
        out=self.root/'report'
        a.save(result,out)
        with self.assertRaises(FileExistsError): a.save(result,out)
        for name in ('rows','pair_rows'):
            with (out/(name+'.csv')).open(encoding='utf-8-sig') as f:
                self.assertEqual(len(list(csv.DictReader(f))),72)
        self.assertEqual(len(json.loads((out/'audit.json').read_bytes())['rows']),72)
        width=None
        for line in (out/'audit.md').read_text().splitlines():
            if line.startswith('|'):
                width=width or line.count('|')
                self.assertEqual(line.count('|'),width)
            else:
                width=None


if __name__=='__main__':
    unittest.main()
