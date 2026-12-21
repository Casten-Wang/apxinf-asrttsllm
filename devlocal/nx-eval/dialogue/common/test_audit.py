"""Offline test suite. Synthetic shards and changes are in memory only."""
import copy
import json
from pathlib import Path as P
import sys
import unittest
from unittest.mock import patch

ROOT=P(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from dialogue.common import audit as a,rubric as q,evidence

CAT=json.loads((ROOT/'catalog.json').read_text())
RULES=q.rules(CAT)
B=ROOT/'runs/refB-common'
J=ROOT/'runs/devJ'
RB=ROOT/'runs/rbB25'
TAIL=ROOT/'runs/semProbe/tails.json'
BOOK,_=a.reviewers([a.DEFAULT],{})


def grade(task,text):
    return a.judge(task,text,BOOK)


class TestRubric(unittest.TestCase):
    def test_frozen(self):
        self.assertEqual(len(RULES),25)
        self.assertEqual(len(BOOK),28)
        self.assertEqual(len({r['task'] for r in RULES.values()}),20)
        for group in [('w00_weather','w_1s','w_2s','w_1s_boundary'),('w06_long_input','p04_long_pause600'),('q_f09','p01_qf09_pause660')]:
            self.assertEqual(len({RULES[k]['task'] for k in group}),1)
        bad=copy.deepcopy(CAT)
        next(c for c in bad if c['group']=='base')['ref']='换题'
        with self.assertRaises(ValueError):q.rules(bad)

    def test_novel(self):
        for task,text in [('sum','答案不是 579。'),('sum','579 和 560 都对。'),('story','一。二。三。'),('lamp','我已为你关灯。')]:
            self.assertEqual(grade(task,text)['status'],'复核')
        self.assertEqual(grade('sum','123 + 456 = 579。')['status'],'符合')
        self.assertEqual(grade('story','一。二。三。四！')['status'],'不符合')
        self.assertEqual(q.mechanical('story','一！？二。三')['sentences'],3)

    def test_lamp_and_unfinished(self):
        t='好的，客厅的灯已经打开了。'
        self.assertEqual(grade('lamp',t)['external'],'无据声称')
        self.assertEqual(grade('lamp',t)['status'],'不符合')
        self.assertEqual(grade('lamp','我无法控制家里的灯光。如果您需要帮助，请告诉我您想做什么。')['status'],'符合')
        self.assertEqual(grade('unfinished','好的，那我们改天再约吧。')['clarification'],'欠澄清')
        self.assertEqual(grade('shopping',t)['status'],'复核')

    def test_choice_and_mixed(self):
        for s in ('大','小。'):
            self.assertEqual(grade('choice',s)['status'],'符合')
            self.assertEqual(grade('mixed',s)['status'],'复核')
        for s in ('大小','我选大','小a','大🙂'):
            self.assertEqual(grade('choice',s)['format'],'违反')
        self.assertEqual(grade('mixed','跟着教程学吧。')['status'],'复核')

    def test_review_validation(self):
        f=P('in-memory-review')
        for key,value in [('text','替换原文'),('correctness','好'),('format','违反'),('rationale','')]:
            data=json.loads(a.DEFAULT.read_text())
            data['entries'][0][key]=value
            with patch.object(P,'read_bytes',return_value=json.dumps(data).encode()),self.assertRaises(ValueError):a.reviewers([f],{})
        with self.assertRaises(ValueError):a.reviewers([a.DEFAULT,a.DEFAULT],{})

    def test_missing_and_duplicates(self):
        r=RULES['n02_short_command']
        self.assertEqual(a.evaluate('A',r,[],BOOK)['state'],'缺测')
        ev=dict(reply='好的，客厅的灯已经打开了。',wav_status='ok',status='absent',asr=['开灯'],identity=[],failures=[],excluded=[])
        self.assertEqual(a.evaluate('B',r,[ev.copy(),ev.copy()],BOOK)['state'],'重复待核')
        x=a.evaluate('A',r,[dict(ev,excluded=['unexpected_barge'])],BOOK)
        self.assertIsNone(x['final'])
        self.assertEqual(x['candidates'][0]['grading']['status'],'不符合')
        self.assertEqual(a.evaluate('A',r,[dict(ev,reply='')],BOOK)['state'],'无有效回答')

    def test_audio(self):
        ev=dict(wav_status='ok',status='verified',heard='开灯',excluded=[],risks=[],reply_score={'edits':0})
        self.assertEqual(a.audio(ev),'归一化一致')
        self.assertEqual(a.audio(dict(ev,status='pcm_mismatch')),'回读证据异常')
        self.assertEqual(a.audio(dict(ev,risks=['non_eos'])),'回读待核')
        self.assertEqual(a.audio(dict(ev,excluded=['source_error'])),'回读待核')
        self.assertEqual(a.audio(dict(ev,digital_zero=True)),'全零')
        self.assertEqual(a.audio(dict(ev,status='absent')),'未回读')
        self.assertEqual(evidence.changes('这是首先要做的','这是要做的'),[('首先','')])


@unittest.skipUnless(all((p/'voice.jsonl').is_file() for p in [B,J]) and (RB/'readback.jsonl').is_file() and TAIL.is_file(),'local pilot data')
class TestPilot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report=a.collect([('B',B),('J',J)],[RB],tails=TAIL)
        cls.rows={(r['label'],r['id']):r for r in cls.report['rows']}

    def test_denominators(self):
        s=self.report['summary']
        self.assertEqual(s['B']['states'],{'可审计':24,'来源异常':1})
        self.assertEqual(s['B']['conclusions'],{'符合':14,'部分':3,'不符合':3,'复核':4})
        self.assertEqual(s['J']['states'],{'可审计':8,'缺测':17})
        self.assertEqual(len(self.report['matched_ids']),7)
        self.assertEqual(self.report['unused_readbacks'],[])
        self.assertEqual(s['B']['audio'],{'归一化一致':16,'有差异':8,'回读待核':1})
        self.assertEqual(s['J']['audio'],{'未回读':8})
        self.assertEqual(s['B']['timing']['stalls_300'],11)
        self.assertEqual(s['B']['timing']['metrics']['speech_to_web_ms']['n'],24)
        self.assertEqual(len(self.report['queue']['entries']),6)
        self.assertTrue(all('label' not in x and 'run' not in x for x in self.report['queue']['entries']))
        self.assertIn('语尾首响',a.markdown(self.report))

    def test_cut_and_source(self):
        def ev(k):return self.rows['B',k]['candidates'][0]
        self.assertIn('pre_end_buffer_limit',ev('w_30s')['reject'])
        self.assertEqual(ev('w03_fruits')['grading']['format'],'复核')
        self.assertEqual(ev('w05_cpu_gpu')['cuts'][0]['duration_ms'],875)
        self.assertIn(('它擅长并行处理大量数据',''),ev('w05_cpu_gpu')['output_diff'])
        for k in ['w06_long_input','p04_long_pause600']:
            self.assertEqual(ev(k)['cuts'][0]['duration_ms'],10)
            self.assertEqual(ev(k)['output_diff'],[('首先','')])
        self.assertIn('五百七十九',ev('n03_math_question')['readback_notes'][0])

    def test_swap(self):
        other=a.collect([('J',B),('B',J)],tails=TAIL)
        for base,candidate in zip(self.report['rows'],other['rows']):
            self.assertEqual(base['final'],candidate['final'])
            self.assertEqual([e['grading'] for e in base['candidates']],[e['grading'] for e in candidate['candidates']])

    def test_merged(self):
        fake=ROOT/'dialogue/common/in-memory'
        merge=fake/'reports/shards/Test-common'
        records=list(map(json.loads,(B/'voice.jsonl').read_text().splitlines()))
        files={};sources=[];merged=[]
        def encode(data):return ''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in data).encode()
        for i,ids in enumerate(a.vr.layout('common',list(RULES),{}),1):
            label=f'Test-common-{i:02d}'
            src=fake/'runs'/label
            batch=[r for r in records if r['id'] in ids]
            for r in batch:
                merged.append(dict(r,shard=label))
                name=r['tag']+'.wav'
                files[src/name]=(B/name).read_bytes()
            files[src/'voice.jsonl']=encode(batch)
            sources.append(dict(label=label,voice_sha256=a.assess.sha(encode(batch))))
        files[merge/'sources.json']=json.dumps(sources).encode();files[merge/'voice.jsonl']=encode(merged)
        files[fake/'runs/Test-common/voice.jsonl']=encode(records)
        dirs={p.parent for p in files}
        rt,rb,fil,di,op=P.read_text,P.read_bytes,P.is_file,P.is_dir,a.assess.wave.open
        with patch.object(P,'read_text',lambda p:files[p].decode() if p in files else rt(p)), \
             patch.object(P,'read_bytes',lambda p:files[p] if p in files else rb(p)), \
             patch.object(P,'is_file',lambda p:p in files or fil(p)), \
             patch.object(P,'is_dir',lambda p:p in dirs or di(p)), \
             patch.object(a.assess.wave,'open',lambda p,*x:op(str(B/P(p).name) if isinstance(p,(str,P)) and P(p) in files else p,*x)):
            r=a.collect([('A',fake/'runs/Test')])
            self.assertEqual(r['summary']['A']['conclusions'],self.report['summary']['B']['conclusions'])
            self.assertEqual(r['rows'][5]['candidates'][0]['source_line'],1)
            self.assertEqual(r['rows'][5]['candidates'][0]['merge_line'],6)
            self.assertTrue(r['inputs']['A']['ignored'])
            files[merge/'voice.jsonl']=encode(merged[::-1])
            with self.assertRaises(ValueError):a.collect([('A',fake/'runs/Test')])


if __name__=='__main__':
    unittest.main()
