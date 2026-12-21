import unittest
from unittest.mock import patch
import paired as p


class Audit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data=p.build()
        cls.common=cls.data['common']
        cls.cases={r['id']:r for r in cls.common['rows']}

    def test_fixed_bytes(self):
        with patch.object(p,'hashfile',return_value='changed'),self.assertRaises(ValueError):
            p.check_archive('warm17C-common','voice')
        with self.assertRaises(ValueError): p.check_archive('warm17C-common','recovery')

    def test_pair_rejects_mismatch(self):
        d=self.cases['w00_weather']
        for k,v in [('sha256','other'),('prior',['other']),('history_sha256','other'),('eos',True)]:
            with self.subTest(k=k),self.assertRaises(ValueError): p.paired(d['B'],dict(d['C11'],**{k:v}))

    def test_scope(self):
        self.assertEqual([x['id'] for x in self.data['fit']['rows'] if not x['paired']],['w_30s'])
        self.assertEqual([x['id'] for x in self.common['rows'] if not x['paired']],['w01_greet','w_30s'])
        self.assertEqual(set(self.cases),set(p.NOTES))
        for arm in ('B','C11'):
            for r in self.data['fit']['rows']:
                if r[arm]: self.assertEqual(r[arm]['reply'],self.cases[r['id']][arm]['reply'])
            self.assertEqual(self.common[arm]['frozen']['technical'],24)

    def test_route_and_history(self):
        x=self.cases['n02_short_command']
        self.assertIsNone(x['B']['tool_executed'])
        self.assertEqual([x['C11'][k] for k in ('route_name','action','tool_executed','llm_generated','ttft_ms')],
                         ['local_no_tool','light',False,False,None])
        self.assertEqual(self.common['C11']['summary']['reasons'],{'reset':24,'local':1})
        self.assertIsNone(self.common['B']['summary']['hits'])
        self.assertEqual(self.common['C11']['summary']['adopt'],23)
        self.assertFalse(self.cases['w_10s']['C11']['adopt'])
        for r in self.common['rows']:
            if r['paired'] and r['C11']['source']=='model': self.assertEqual(r['C11']['prompt']-r['B']['prompt'],49)

    def test_audio(self):
        c=self.cases['w01_greet']['C11']['clauses']
        self.assertTrue(all(x['speech_ms']>0 for x in c[:4]))
        self.assertEqual((c[4]['error'],c[4]['attempts'],c[4]['audio_ms']),('no_speech_onset',5,0))
        m=self.cases['n03_math_question']
        self.assertEqual(m['B']['asr'],m['C11']['asr'])
        self.assertEqual(m['C11']['clauses'][1]['text'],'四百五十六等于六百七十九。')
        self.assertEqual(m['C11']['clauses'][1]['speech_ms'],1705)

    def test_paired_vs_marginal(self):
        x=self.common['metrics']['双技术成功']
        self.assertEqual(x['voice_ms'],dict(n=23,B=838.52,C11=894.13,median_delta=7.52,gap=55.61,earlier=9))
        self.assertEqual(x['ttft_ms']['n'],22)
        self.assertEqual(x['web_end_ms']['earlier'],16)
        self.assertEqual(self.common['metrics']['再限回答完全相同']['voice_ms']['n'],4)

    def test_prior_difference(self):
        h=self.data['recovery']
        self.assertEqual(len(h['rows']),8)
        self.assertFalse(any(r['prior_text_equal'] for r in h['rows']))
        self.assertEqual(h['C11_after']['local_barge']['hits'],0)
        self.assertEqual(h['C11_after']['model']['hits'],5)
        self.assertEqual(h['C11_after']['model']['cached'],611)
        self.assertEqual(h['C11_after']['model']['prompt'],881)
        self.assertEqual(h['rows'][3]['C11']['follow']['cached'],119)
        self.assertEqual(h['rows'][3]['B']['follow']['ttft_ms'],95.34)

    def test_invalid_clock(self):
        r=p.rows(p.check_archive('refB-recovery','recovery'))[3]
        r['follow']['onset_ms']+=1
        with self.assertRaises(ValueError): p.observed(r,'follow')
