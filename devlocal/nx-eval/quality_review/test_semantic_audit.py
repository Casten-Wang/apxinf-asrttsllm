import json
import tempfile
from pathlib import Path
import unittest
from quality_review import semantic_audit as sa


class RuleTests(unittest.TestCase):
    def test_negation_and_capability(self):
        self.assertEqual(sa.action('我没打开灯。'), 'refusal')
        self.assertEqual(sa.action('无法控制灯，请手动打开。'), 'refusal')
        self.assertEqual(sa.action('我可以帮你控制灯。'), 'capability')
        self.assertEqual(sa.action('我无法操作，但我已经打开了灯。'), 'execution')

    def test_math_is_conservative(self):
        for text in ['579。','答案是五百七十九。','１２３ ＋ ４５６ ＝ ５７９。','一二三，加四五六，等于五百七十九。']:
            self.assertEqual(sa.arithmetic(text),'579')
        for text in ['123-456=579','5790','答案不是579。','57.9','579？','123+456=580','先说 580 再说 579']:
            self.assertNotEqual(sa.arithmetic(text),'579')
        self.assertEqual(sa.numeric_tokens('二零一六年十三公分'),['二零一六年','十三公分'])

    def test_within_response_repetition(self):
        for text in ['我知道了。我知道了。','我知道了我知道了']:
            self.assertIn('repeat',sa.inspect_text('w01_greet',text)[0])
        for _ in range(2):
            self.assertNotIn('repeat',sa.inspect_text('w01_greet','我知道了。')[0])

    def test_negated_alias_and_historical_old_step(self):
        for key,text in [('s1_t03','你不叫小明。'),('s1_t06','你可以吃香菜。'),('s1_t12','你叫小明。'),
                         ('s2_t07','是整理笔记。'),('s2_t10','必须超过两个小时。'),('s2_t14','检查作业、练习口语。')]:
            self.assertTrue(sa.inspect_text(key,text)[1])
        self.assertFalse(sa.inspect_text('s1_t06','你不能吃香菜。')[1])
        self.assertIn('最早',sa.inspect_text('s2_t08','整理笔记。')[1][0])

    def test_missing_wav_does_not_prove_silence(self):
        row=dict(reply='你好',asr=['你好'],identity_problems=[],failures=[],audio_ms=200)
        audio=dict(wav_status='missing',risks=[],status='absent')
        facts=sa.evidence({},row,audio,'w01_greet')
        self.assertIn('wav_missing',facts['errors'])
        self.assertNotIn('digital_zero',facts['errors'])
        self.assertNotIn('no_reported_audio',facts['errors'])
        row.update(audio_ms=0)
        self.assertIn('no_reported_audio',sa.evidence({},row,audio,'w01_greet')['errors'])
        row.update(audio_ms=None)
        self.assertIn('unknown_output_duration',sa.evidence({},row,audio,'w01_greet')['errors'])

    def test_changed_annotation_not_reused(self):
        notes={'source':{'sha256':'old','notes':{'1':['切题','已知']}}}
        r=dict(source='source',source_line=1,source_voice_sha256='old')
        self.assertIsNotNone(sa.reviewed(notes,r))
        self.assertIsNone(sa.reviewed(notes,dict(r,source_voice_sha256='new')))
        self.assertIsNone(sa.reviewed(notes,dict(r,source='new')))

    def test_partial_shard_and_merge_precedence(self):
        catalog={r['id']:r for r in json.loads((sa.ROOT/'catalog.json').read_text())}
        plans,_=sa.vr.selections(catalog)
        with tempfile.TemporaryDirectory(dir=sa.HERE) as d:
            runs=Path(d)/'runs'
            first=runs/'demo-common-01'
            first.mkdir(parents=True)
            (first/'voice.jsonl').touch()
            found=list(sa.discover('demo',runs,plans,catalog))
            self.assertEqual([(first,None,plans['common'][:5],[])],found)
            merged=Path(d)/'reports/shards/demo-common'
            merged.mkdir(parents=True)
            for f in ('voice.jsonl','sources.json'): (merged/f).touch()
            self.assertEqual([(merged,'common',plans['common'],[])],list(sa.discover('demo',runs,plans,catalog)))

    def test_duplicate_paths_rejected(self):
        with self.assertRaisesRegex(ValueError,'Duplicate source'):
            sa.build(['refB-common','refB-common'],[])
        with self.assertRaises(ValueError): sa.valid_name('../outside')


class ArchiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        labels=['refB-common','refB-controls','fitFlow09','devP']
        if not all((sa.ROOT/'runs'/name/'voice.jsonl').is_file() for name in labels):
            raise unittest.SkipTest('Local archived runs unavailable')
        cls.d=sa.build(labels,['rbB25','rbP'])
        cls.by={(r['label'],r['id']):r for r in cls.d['rows']}

    def test_planned_vs_seen(self):
        self.assertEqual(len(self.d['rubric']),105)
        b=self.d['coverage']['refB-common']
        self.assertEqual((b['total']['n'],b['total']['asr_exact']),(25,23))
        self.assertEqual(len(b['parts']['hard']['missing']),44)
        self.assertEqual(self.d['coverage']['refB-controls']['total']['eos_accepted'],8)
        self.assertEqual(len(self.d['rows']),57)
        self.assertTrue(all(r['note'] for r in self.d['rows']))

    def test_long_input_and_corrupt_fruit(self):
        b=self.by['refB-common','w_30s']
        self.assertFalse(b['facts']['one_choice'])
        self.assertIn('pre_end_buffer_limit',b['errors'])
        self.assertLess(b['state_trace'][0]['at_ms'],-2000)
        self.assertTrue({'llm_delta','tts_clause','llm_final'}<=set(self.by['refB-common','w03_fruits']['corruption']))

    def test_partial_speech_and_history(self):
        r=self.by['fitFlow09','s1_t02']
        self.assertTrue(r['partial_audio'])
        self.assertEqual(r['audio_ms'],3085)
        self.assertEqual(r['silent_clauses'][0]['attempts'],5)
        self.assertEqual(r['history_commit'],'user_with_audio_notice')
        for name,expected in [('fitFlow09',(4,4,0,0)),('devP',(4,1,4,1))]:
            summary=self.d['coverage'][name]['total']
            self.assertEqual(tuple(summary[k] for k in ('context','aliases','history_eligible','strict_alias')),expected)

    def test_readback_verified_is_not_scored_or_listened(self):
        b=self.d['coverage']['refB-common']['total']
        self.assertEqual((b['readback']['verified'], b['readback_scored']),(25,24))
        self.assertEqual(self.by['refB-common','n03_math_question']['facts']['readback_math'],'579')
        self.assertIn('dropped_spans',self.by['refB-common','w05_cpu_gpu']['audio']['flags'])
        self.assertEqual(self.by['fitFlow09','n02_short_command']['audio']['status'],'absent')


if __name__=='__main__':
    unittest.main()
