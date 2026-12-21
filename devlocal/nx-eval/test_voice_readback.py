"""Offline tests for voice_readback.py. No network, synthetic files in memory only."""
import copy
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import wave

import voice_readback as v


class Audit(unittest.TestCase):
    def setUp(self):
        self.item=dict(ref='注意防寒。记得戴手套。',clause_text='注意防寒。记得戴手套。',
                       group='base',epochs=[1],expected_bytes=480,line=1,excluded=[],failed_clauses=[])
        self.row=dict(merge=None,merge_line=1,excluded=[],risks=[],wav_status='ok',pcm_sha256='h',
                      chunks=[dict(start_sample=0,end_sample=240,asr_input_sha256='a')])

    def verify(self,heard,modify=None,n=1):
        evidence=dict(self.item,run='runs/example',pcm_sha256='h',status='ok',heard=heard,
                      score=v.rb.score(self.item['ref'],heard),
                      chunks=[dict(self.row['chunks'][0],text=heard,stopped_reason='eos')])
        if modify:
            modify(evidence)
        r=copy.deepcopy(self.row)
        r['status']=v.verify(r,self.item,[('uri',evidence,dict(script_match=True,model='a'))]*n)
        return r

    def test_drop_repeat_and_empty_are_distinct(self):
        self.assertEqual(self.verify('注意防寒。')['flags'],['missing_sentences','dropped_spans'])
        self.assertEqual(self.verify('注意防寒。记得戴手套。记得戴手套。')['flags'],['repeated_sentences','repeated_phrases'])
        empty=self.verify('')
        self.assertIn('empty_chunk',empty['risks'])
        self.assertEqual(empty['reply_score']['cer'],1)
        self.assertTrue(empty['scored'])

    def test_invalid_or_duplicate_evidence(self):
        for key,alter in [('identity_mismatch',lambda q:q.update(ref='错')),
                          ('pcm_mismatch',lambda q:q.update(pcm_sha256='x')),
                          ('chunks_mismatch',lambda q:q['chunks'][0].update(asr_input_sha256='x')),
                          ('score_mismatch',lambda q:q.update(heard='x')),
                          ('score_mismatch',lambda q:q.update(score={})),
                          ('failed',lambda q:q.update(status='error'))]:
            actual=self.verify('注意防寒。',alter)
            self.assertEqual(actual['status'],key)
            self.assertFalse(actual['scored'])
        self.assertEqual(self.verify('',n=2)['status'],'duplicate')
        self.assertEqual(self.verify('',n=0)['status'],'absent')
        self.assertIsNone(v.stats([])['reply_score']['flags']['missing_sentences'])

    def test_source_exclusion(self):
        self.row['excluded']=['multi_epoch']
        r=self.verify('注意防寒。')
        self.assertEqual(r['status'],'verified')
        self.assertFalse(r['scored'])

    def test_merged_line(self):
        self.row.update(merge='example',merge_line=9)
        self.assertEqual(self.verify('好')['status'],'identity_mismatch')
        self.assertEqual(self.verify('好',lambda q:q.update(line=9))['status'],'verified')

    def test_quiet_and_invalid(self):
        for level,zero,quiet in [(0,True,True),(10,False,True),(400,False,False)]:
            b=io.BytesIO()
            with wave.open(b,'wb') as w:
                w.setparams((1,2,24000,0,'NONE',''))
                w.writeframes(level.to_bytes(2,'little')*240)
            with patch.object(Path,'read_bytes',return_value=b.getvalue()),patch.object(Path,'is_file',return_value=True):
                a=v.inspect_wav(Path('x.wav'),self.item)
                self.assertEqual((a['digital_zero'],a['quiet']),(zero,quiet))
                self.assertEqual(v.inspect_wav(Path('x.wav'),dict(self.item,expected_bytes=2))['wav_status'],'invalid')
        with patch.object(Path,'is_file',return_value=False):
            for reported,status in [(True,'missing'),(False,'no_output')]:
                self.assertEqual(v.inspect_wav(Path('x.wav'),dict(reported_audio=reported))['wav_status'],status)

    @unittest.skipUnless((v.ROOT/'runs/rbD/readback.jsonl').exists(),'requires captured rbD')
    def test_captured(self):
        folders=[(s,v.ROOT/'runs'/s) for s in ('devB','devD','devJ','refB-common')]
        with patch.object(v.rb,'transcribe',side_effect=AssertionError('network not allowed')):
            r=v.collect(folders,[v.ROOT/'runs/rbD'])
        self.assertEqual(r['unmatched'],[])
        self.assertEqual((r['total']['verified'],r['total']['wav'],r['total']['digital_zero']),(20,56,0))
        self.assertIn('记得不要吃香菜哦',v.markdown(r))
        self.assertIn('file:///',v.markdown(r))
        json.dumps(r,allow_nan=False)
        b,d,j,ref=r['batches']
        self.assertEqual([x['stats']['reply_score']['edits'] for x in [b,d,j,ref]],[17,2,None,None])
        self.assertEqual([x['stats']['reply_score']['ref_chars'] for x in [b,d]],[513,513])
        self.assertEqual(b['setup']['reply_score']['flags']['dropped_spans'],2)
        self.assertEqual(b['non_setup']['reply_score']['flags']['dropped_spans'],0)
        self.assertEqual(ref['stats']['excluded'],1)


if __name__=='__main__':
    unittest.main()
