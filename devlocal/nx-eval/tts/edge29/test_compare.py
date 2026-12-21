"""Read-only regression on archived C11 events, B readback, and in-memory edge cases."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from tts.edge29 import compare as c


class Pilot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder=c.evidence.RUNS/'warm17C-common'
        cls.raw=c.records(cls.folder/'voice.jsonl')
        cls.rows={r['id']:c.inspect(cls.folder,r,line,{})for line,r in enumerate(cls.raw,1)if r['id'] in c.IDS}
        cls.arm=dict(name=cls.folder.name,arm='C11',rows=cls.rows,identity='fixture',logs='matched',errors=[])
        cls.b=c.evidence.RUNS/'refB-common'
        cls.wave=c.records(cls.b/'voice.jsonl')[6]
        cls.rb=c.records(c.evidence.RUNS/'rbB25/readback.jsonl')[6]
        cls.key=(cls.rb['run'],cls.rb['tag'])
        cls.record=c.inspect(cls.b,cls.wave,7,{cls.key:[(7,cls.rb)]})

    def test_pilot_pinned(self):
        self.assertIn("all '"+c.CMD+"'",(c.ROOT/'edge28/pilot.sh').read_text())
        self.assertEqual(set(self.rows),set(c.IDS))
        left,right=[c.load_record((c.ROOT/(a+'.json')).read_bytes()) for a in c.ARMS]
        self.assertEqual(right.pop(c.SECOND),'6')
        self.assertEqual(left,right)
        self.assertEqual(left['CLAUSE_NEXT_SOFT_MIN_CHARS'],'9')
        self.assertTrue(left['GW_LOCAL_CALC']==left['TTS_URL_NOTICE']=='1')

    def test_first_boundary(self):
        r=self.rows['w00_weather']
        self.assertAlmostEqual(r['second_packet_ms'],2032.39)
        self.assertAlmostEqual(r['second_wait_ms'],719.33)
        self.assertAlmostEqual(r['second_gap_ms'],298.26)
        self.assertAlmostEqual(r['second_gap_ms'],r['second_wait_ms']-r['second_reserve_ms']+20)
        self.assertEqual(self.rows['w03_fruits']['second_gap_ms'],0)
        self.assertIsNone(self.rows['n02_short_command']['second_gap_ms'])
        for r in self.rows.values():
            self.assertAlmostEqual(r['gap_ms'],(r['second_gap_ms'] or 0)+r['later_gap_ms']+r['inside_gap_ms'])
            self.assertAlmostEqual(r['end_ms'],r['pcm_ms']+20+r['audio_ms']+sum(g['gap_ms']for g in r['timing']['gaps']))

    def test_actual_failures(self):
        url=self.rows[c.GREET]
        self.assertEqual(url['failed'],1)
        self.assertTrue(url['target']['web'])
        self.assertFalse(url['target']['spoken_match'])
        self.assertFalse(url['target']['output'])
        self.assertEqual(url['clauses'][-1]['attempts'],5)
        self.assertGreaterEqual(url['retries'],4)
        self.assertFalse(self.rows[c.MATH]['target']['web'])
        self.assertFalse(self.rows[c.MATH]['target']['local_calc'])

    def test_math_evidence(self):
        r=deepcopy(self.rows[c.MATH])
        r.update(reply=c.ANSWER,spoken=c.ANSWER,ui_match=True,
                 source=dict(llm_generated=False,tool_executed=False,reply_source='local_calculation',calculation_op='add'))
        r['clauses']=[dict(r['clauses'][0],text=c.ANSWER,active_ms=660)]
        self.assertEqual(c.target(r)['verdict'],'发音待核')
        for text in ('等于五百七十九。','等于579。','等于５７９！'):
            r['rb']=dict(status='matched',heard=text)
            self.assertEqual(c.target(r)['verdict'],'回读支持完整')
        for text in ('等于五百七十','等于六百七十九','等于1579','等于5.79','等于-579','5-79','等于5790',''):
            r['rb']['heard']=text
            self.assertEqual(c.target(r)['readback'],'回读未吻合')
        r['rb']['heard']='五百七十九'
        self.assertEqual(c.target(r)['readback'],'仅数值吻合')
        r['rb']['heard']=c.ANSWER
        r['clauses'][0]['tail_cut']=True
        self.assertEqual(c.target(r)['verdict'],'文本、路由或输出异常')
        r['clauses'][0].update(tail_cut=False,active_ms=10)
        self.assertEqual(c.target(r)['verdict'],'活动过短，需听检')
        r['source']['llm_generated']=True
        self.assertFalse(c.target(r)['local_calc'])

    def test_url_substitution(self):
        r=deepcopy(self.rows[c.GREET])
        r['clauses']=r['clauses'][:4]
        r['clauses'][-1]['text']='更多信息请访问，链接请看屏幕。'
        r['spoken']=''.join(q['text'] for q in r['clauses'])
        t=c.target(r)
        self.assertTrue(t['web'] and t['spoken_match'] and t['output'])
        self.assertEqual(t['verdict'],'发音待核')
        r['rb']=dict(status='matched',heard='更多信息，请访问。链接请看屏幕。')
        self.assertEqual(c.target(r)['verdict'],'回读支持完整')
        r['rb']['heard']='链接请看屏'
        self.assertEqual(c.target(r)['verdict'],'需听检')
        self.assertFalse(c.target(dict(r,spoken=r['spoken']+'github'))['spoken_match'])
        self.assertFalse(c.target(dict(r,ui_match=False))['web'])
        self.assertFalse(c.target(dict(r,reply=r['spoken']))['web'])
        self.assertEqual(c.target(dict(r,reply='您好',spoken='您好'))['verdict'],'未生成链接，未验证')

    def test_readback_real_audio(self):
        self.assertEqual(len(self.rb['chunks']),2)
        self.assertEqual(self.record['rb']['status'],'matched')
        self.assertEqual(self.record['rb']['heard'],self.rb['heard'])
        self.assertEqual(c.verify_readback(self.b,self.record,{}),{'status':'missing'})
        aliases={('runs/wrong',self.key[1]):[(7,self.rb)]}
        self.assertEqual(c.verify_readback(self.b,self.record,aliases)['status'],'missing')
        self.assertEqual(c.verify_readback(self.b,self.record,{self.key:[(7,self.rb)]*2})['status'],'duplicate')

    def test_reject_readback_mismatch(self):
        for k,v in [('ref','abc'),('clause_text','abc'),('pcm_sha256','bad'),('line',1),('run','other'),('heard','发音完整'),('expected_bytes',1),('excluded',['barge']),('epochs',[2]),('chunks',[])]:
            bad=dict(self.rb,**{k:v})
            self.assertEqual(c.verify_readback(self.b,self.record,{self.key:[(7,bad)]})['status'],'rejected',k)
        for k,v in [('asr_input_sha256','mismatch'),('start_sample',9),('samples_16k',1),('stopped_reason','timeout')]:
            bad=deepcopy(self.rb)
            bad['chunks'][0][k]=v
            self.assertEqual(c.verify_readback(self.b,self.record,{self.key:[(7,bad)]})['status'],'rejected',k)

    def test_controlled_comparison(self):
        other=deepcopy(self.arm)
        k='w00_weather'
        r=other['rows'][k]
        r['end_ms']-=80
        r['second_packet_ms']+=70
        r['clauses'][1]['text']='不同切分'
        d=c.compare(self.arm,other,dict(status='missing'))
        self.assertTrue(d['admitted'])
        self.assertEqual(d['summaries']['strict']['end_ms']['mean_delta'],-10)
        self.assertEqual(d['summaries']['strict']['second_packet_ms']['n'],7)
        self.assertAlmostEqual(d['summaries']['strict']['second_packet_ms']['mean_delta'],10,places=8)
        self.assertEqual(d['summaries']['complete']['end_ms']['n'],7)
        self.assertEqual(d['summaries']['changed']['end_ms']['n'],1)
        self.assertIn('含异常音频',c.direction(d))
        self.assertIn('回读',c.report(d))
        self.assertEqual(d['summaries']['all']['readback_paired'],0)
        self.assertEqual(d['summaries']['all']['paired_cer'],[])

    def test_separate_denominators(self):
        other=deepcopy(self.arm)
        rows=other['rows']
        rows[c.IDS[0]]['asr']=['变更']
        rows[c.IDS[1]]['reply']='变更'
        rows[c.IDS[2]]['interrupted']=True
        rows[c.IDS[3]]['ui_match']=False
        rows[c.IDS[4]]['input_sha256']='different'
        d=c.compare(self.arm,other,dict(status='missing'))
        self.assertEqual(len(d['pairs']),7)
        self.assertFalse(d['admitted'])
        self.assertEqual(d['summaries']['strict']['end_ms']['n'],3)
        self.assertNotIn('更早播完',c.direction(d))
        self.assertFalse(c.compare(self.arm,dict(self.arm,identity='other'),{})['admitted'])
        self.assertFalse(c.compare(self.arm,dict(self.arm,errors=['bad logs']),{})['admitted'])

    def test_missing_archive(self):
        missing=dict(self.arm,identity=None,rows={},errors=['missing'])
        d=c.compare(self.arm,missing,dict(status='missing'))
        self.assertFalse(d['admitted'])
        self.assertEqual(d['summaries'],{})
        self.assertIn('缺证据',c.report(d))
        self.assertIn('暂不下提速结论',c.report(d))

    def test_reject_bad_packet_and_epoch(self):
        raw=deepcopy(self.raw[0])
        raw['pcm_ms']+=1
        with self.assertRaisesRegex(ValueError,'first_packet'):
            c.inspect(self.folder,raw,1,{})
        raw=deepcopy(self.raw[0])
        next(e for _,e in raw['events'] if e['type']=='llm_delta')['epoch']+=1
        with self.assertRaisesRegex(ValueError,'delta_epoch'):
            c.inspect(self.folder,raw,1,{})


if __name__=='__main__':
    unittest.main(verbosity=2)
