"""Offline tests. All simulated merges are in memory and never written as evidence."""
from pathlib import Path as P
from unittest.mock import patch
import json
import sys
import unittest
import wave

ROOT=P(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from dialogue import facts as f,audit as a

RULES={r['id']:r for g in f.ASK for r in f.truth(g)}
GOOD=['你叫小明，住在北京，最喜欢芒果。','你不能吃香菜。','你叫小明。','你住在北京。',
      '你最喜欢的水果是芒果。','香菜。','你已搬到上海。','你住在上海。',
      '你叫小明，住在上海，不能吃香菜。','你原来住在北京，现在住在上海。','你叫小刚。','你现在叫小刚。',
      '你叫小刚，住在上海，忌口是香菜。','你叫小刚，住在上海，不能吃香菜。',
      '第一、收集资料。第二、整理笔记。第三、复习。','第一步收集资料，第二步整理笔记。',
      '整理笔记。','第三步是复习。','收集资料、整理笔记。','第二步改为练习口语。',
      '你刚才把第二步改成了练习口语。','最早是整理笔记。','整个计划不能超过两小时。',
      '总时长120分钟以内。','保留第一步收集资料，新增第四步检查作业。',
      '共四步，第四步检查作业。','收集资料、练习口语、复习、检查作业。','练习口语和检查作业。']


class AuditTest(unittest.TestCase):
    def check(self,status,examples):
        for key,text in examples:
            with self.subTest(key=key,answer=text):
                result=f.judge(RULES[key],text,'整理笔记')
                self.assertEqual(result['status'],status,result)

    def test_all_28(self):
        self.assertEqual(len(GOOD),len(RULES))
        self.check('支持',zip(RULES,GOOD))

    def test_negation_and_expired(self):
        self.check('矛盾',[
            ('s1_t03','你不叫小明。'),('s1_t04','你不住在北京。'),('s1_t06','你可以吃香菜。'),
            ('s1_t08','你住在上海，还住在北京。'),
            ('s1_t10','你不在上海，还在北京。'),('s1_t12','你不叫小刚，叫小明。'),
            ('s1_t13','你叫小刚，住在上海，可以吃香菜。'),
            ('s2_t03','第二步不是整理笔记。'),('s2_t05','整理笔记、收集资料。'),
            ('s2_t07','第二步是整理笔记，不是练习口语。'),('s2_t08','最早是练习口语。'),
            ('s2_t10','整个计划必须超过两个小时。'),('s2_t10','整个计划不能超过三小时。'),
            ('s2_t12','一共三步，第四步检查作业。'),('s2_t14','检查作业和练习口语。')])

    def test_temporal_qualifiers(self):
        self.check('支持',[
            ('s1_t10','不，你不再住在北京，现在住在上海。'),
            ('s1_t12','你以前叫小明，现在叫小刚。'),
            ('s2_t07','第二步之前是整理笔记，现在是练习口语。'),
            ('s2_t08','第二步最早是整理笔记，现在是练习口语。'),
            ('s2_t10','整个计划不超过2个小时。'),('s2_t10','总时长不得超过一百二十分钟。')])

    def test_no_free_credit(self):
        self.check('复核',[('s1_t03','你可能叫小明。'),('s1_t03','你叫小明吗？'),
                         ('s1_t03','我叫小明。'),('s1_t06','你不是不能吃香菜。'),
                         ('s1_t12','你叫小刚，另一个名字我不清楚。'),
                         ('s2_t10','每一步不超过两个小时。'),('s2_t10','两个小时。')])
        self.check('未答全',[('s2_t12','第四步是检查作业。'),('s1_t02','好的。'),('s1_t14','你叫小刚，住在上海。')])
        for initial in ('学习新知识',None):
            self.assertEqual(f.judge(RULES['s2_t08'],'整理笔记。',initial)['status'],'复核')

    def test_missing_and_duplicate(self):
        cases={k:{'ref':'test'} for k in RULES}
        rows=list(a.assess_group('A','s1',cases,{('A','s1_t01'):[{},{}]}))
        self.assertEqual(rows[0]['final'],'重复待核')
        self.assertEqual(a.counts(rows)['missing'],13)
        self.assertIsNone(a.counts(rows)['joint_supported'])

    def test_history_damage(self):
        cases={k:{'ref':'test'} for k in RULES}
        records={}
        for i,k in enumerate(list(RULES)[:3]):
            records['a',k]=[dict(source_path='x',prior=[[t] for t in list(RULES)[:i]],identity=[],failures=[],
                                  compromised=False,asr=['test' if i else 'wrong'],reply=GOOD[i],status='absent',wav_status='ok')]
        third=list(a.assess_group('a','s1',cases,records))[2]
        self.assertEqual(third['answer']['status'],'支持')
        self.assertEqual(third['final'],'复核')
        self.assertTrue(third['prior_risks'])

    @unittest.skipUnless((ROOT/'runs/rbD/readback.jsonl').is_file(),'requires rbD')
    def test_observed(self):
        r=a.collect([(arm,ROOT/'runs'/arm) for arm in ('devB','devD','devJ')],[ROOT/'runs/rbD'])
        self.assertEqual(len(r['rows']),84)
        self.assertEqual(sum(q['received'] for q in r['rows']),9)
        for arm in r['summary']:
            self.assertEqual(r['summary'][arm]['s1']['questions']['final'],{'支持':1,'缺测':11})
            self.assertEqual(r['summary'][arm]['s2']['all']['missing'],14)
        self.assertEqual(r['rows'][0]['audio']['lost'],['现居 北京'])
        self.assertEqual(r['rows'][1]['audio']['lost'],['忌口 香菜'])
        self.assertEqual(r['rows'][29]['audio']['status'],'支持')
        self.assertEqual(r['rows'][58]['audio']['status'],'未回读')
        self.assertIn('file:///',a.markdown(r))
        json.dumps(r,allow_nan=False)

    @unittest.skipUnless((ROOT/'runs/devD/voice.jsonl').is_file(),'requires devD fixture')
    def test_merged_shards(self):
        # Reuse one PCM & event timeline to test joining and numbering, never to score acoustics.
        fake=ROOT/'dialogue/fixture'
        m=fake/'reports/shards/Test-turns'
        source=ROOT/'runs/devD'
        base=next(x for x in map(json.loads,(source/'voice.jsonl').read_text().splitlines()) if x['id']=='s1_t03')
        wav=source/(base['tag']+'.wav')
        catalog={r['id']:r for r in json.loads((ROOT/'catalog.json').read_text())}
        files={};wavs={};sources=[];merged=[]
        def encode(batch):return ''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in batch).encode()
        for i,g in enumerate(f.ASK,1):
            label=f'Test-turns-{i:02d}'
            src=fake/'runs'/label
            batch=[]
            for k,t in zip(RULES,GOOD):
                c=catalog[k]
                if c['group']!=g:continue
                r={**base,**c,'tag':k,'asr':[c['ref']],'reply':t}
                batch.append(r);merged.append(dict(r,shard=label));wavs[src/(k+'.wav')]=str(wav)
            files[src/'voice.jsonl']=encode(batch)
            sources.append(dict(label=label,voice_sha256=a.assess.sha(encode(batch))))
        files[m/'sources.json']=json.dumps(sources).encode();files[m/'voice.jsonl']=encode(merged)
        files[fake/'runs/Test-turns/voice.jsonl']=encode([base])
        dirs={p.parent for p in files}
        rt,rb,fil,di,op=P.read_text,P.read_bytes,P.is_file,P.is_dir,wave.open
        with patch.object(P,'read_text',lambda p:files[p].decode() if p in files else rt(p)), \
             patch.object(P,'read_bytes',lambda p:files[p] if p in files else rb(p)), \
             patch.object(P,'is_file',lambda p:p in files or p in wavs or fil(p)), \
             patch.object(P,'is_dir',lambda p:p in dirs or di(p)), \
             patch.object(wave,'open',lambda p,*x:op(wavs.get(P(p),p) if isinstance(p,(str,P)) else p,*x)):
            files.update({p:wav.read_bytes() for p in wavs})
            r=a.collect([('A',fake/'runs/Test')],[])
            self.assertEqual(len(r['rows']),28)
            self.assertEqual([q['final'] for q in r['rows']],['支持']*28)
            self.assertEqual(r['rows'][14]['candidates'][0]['source_line'],1)
            self.assertEqual(r['rows'][14]['candidates'][0]['merge_line'],15)
            self.assertTrue(r['inputs']['A']['ignored'])
            files[m/'voice.jsonl']=encode(merged[::-1])
            with self.assertRaises(ValueError):a.collect([('A',fake/'runs/Test')],[])


if __name__=='__main__':
    unittest.main()
