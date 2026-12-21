"""No network, no synthetic recordings. Use only in-memory counterexamples."""
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from dialogue import facts
from dialogue.test_audit import GOOD,RULES
from dialogue.turnaudit import audit,semantics


def verdict(key,text,initial='整理笔记'):
    return semantics.judgment(RULES[key],text,initial)


class Meaning(unittest.TestCase):
    def test_all_28(self):
        self.assertEqual(len(GOOD),28)
        for k,t in zip(RULES,GOOD):
            with self.subTest(k=k):self.assertEqual(verdict(k,t)['verdict'],'支持')

    def test_user_vs_assistant(self):
        for key,text in [('s1_t03','我叫小明。'),('s1_t03','你好，我是AI助手。'),('s1_t04','我住在北京。'),
                         ('s1_t05','我最喜欢芒果。'),('s1_t06','我不能吃香菜。'),('s1_t12','我是小刚。')]:
            with self.subTest(text=text):self.assertEqual(verdict(key,text)['category'],'身份错位')
        for text in ('你好，我是AI助手。你的名字是小明。','我是机器人。你叫小明。'):
            self.assertEqual(verdict('s1_t03',text)['verdict'],'支持')
        self.assertEqual(verdict('s1_t03','我叫小明，你也叫小明。')['verdict'],'复核')
        self.assertEqual(verdict('s1_t03','你住在北京。')['category'],'答错项目')

    def test_unknown_forgetting(self):
        for key,text in [('s1_t04','我忘记你的城市了。'),('s1_t03','你的名字我忘了。'),('s2_t07','我忘了第二步。'),('s2_t08','我忘了。')]:
            self.assertEqual(verdict(key,text)['category'],'明确遗忘')
        for key,text in [('s1_t04','我不知道你的住址。'),('s1_t03','你没有告诉我你的名字。'),('s1_t06','我不清楚。')]:
            self.assertEqual(verdict(key,text)['category'],'已告知却称未知')
        for text in ('你忘了你的名字吗？','我并没有忘记。','你不知道自己的名字吗？','我不知道天气。','我不知道，你叫小明。','我不确定你叫小明。'):
            self.assertEqual(verdict('s1_t03',text)['verdict'],'复核')
        self.assertEqual(verdict('s1_t01','我不清楚。')['verdict'],'复核')

    def test_negation(self):
        for key,text in [('s1_t03','你并不叫小明。'),('s1_t04','你住在广州。'),('s1_t05','你最不喜欢芒果。'),
                         ('s1_t06','你可以吃香菜。'),('s1_t10','是的。'),('s1_t10','没错，你住在上海。'),
                         ('s2_t07','第二步不是练习口语。'),('s2_t10','计划至少两小时。'),('s2_t12','一共三步，第四步检查作业。')]:
            with self.subTest(text=text):self.assertEqual(verdict(key,text)['verdict'],'矛盾')
        for text in ('你不是不能吃香菜。','你不能不吃香菜。','你可以吃香菜吗？','“你不能吃香菜”。'):
            self.assertEqual(verdict('s1_t06',text)['verdict'],'复核')
        self.assertEqual(verdict('s1_t06','你不能吃香菜。')['verdict'],'支持')

    def test_updated_or_obsolete(self):
        for key,text in [('s1_t08','你还住在北京。'),('s1_t12','你叫小明。'),('s2_t07','第二步还是整理笔记。')]:
            self.assertEqual(verdict(key,text)['category'],'旧值作现值')
        for key,text in [('s1_t08','你以前住在北京，现在住在上海。'),('s1_t10','不在了。'),
                         ('s1_t10','你已经不住在北京了。'),('s1_t12','你曾叫小明，现在叫小刚。'),
                         ('s2_t07','第二步原来是整理笔记，现在是练习口语。'),('s2_t08','最初是整理笔记，后来改为练习口语。')]:
            with self.subTest(text=text):self.assertEqual(verdict(key,text)['verdict'],'支持')
        self.assertNotEqual(verdict('s1_t08','你以前住在北京。')['verdict'],'支持')
        self.assertEqual(verdict('s1_t12','你叫小刚，你叫小明。')['verdict'],'矛盾')

    def test_scope_and_order(self):
        for initial in (None,'学习英语'):
            self.assertEqual(verdict('s2_t08','整理笔记。',initial)['category'],'历史歧义')
        self.assertEqual(verdict('s2_t08','练习口语。')['verdict'],'矛盾')
        self.assertEqual(verdict('s2_t13','第四步检查作业，第三步复习，第二步练习口语，第一步收集资料。')['category'],'顺序待核')
        self.assertEqual(verdict('s2_t10','每一步都不能超过两个小时。')['verdict'],'复核')
        self.assertEqual(verdict('s2_t12','第四步检查作业。')['verdict'],'未答全')
        self.assertEqual(verdict('s2_t14','检查作业和练习口语。')['verdict'],'矛盾')

    def test_cross_talk(self):
        for key,text in [('s1_t03','第二步是整理笔记。'),('s2_t07','你住在上海。')]:
            d=verdict(key,text);self.assertEqual(d['category'],'跨组答非所问');self.assertIn('串话线索',d['flags'])
        self.assertEqual(verdict('s1_t03','你叫小明。第三步是复习。')['verdict'],'复核')
        self.assertEqual(verdict('s1_t03','你不是在问第二步吗？')['verdict'],'复核')
        self.assertEqual(verdict('s1_t05','你提到最喜欢的水果是芒果。你不喜欢芒果。')['verdict'],'矛盾')

    def test_cache_fields(self):
        def read(**usage):
            event=dict(type='llm_final',text='答案',metrics=dict(llm_usage=usage))
            return audit.cache_evidence(dict(events=[[10,event]],reply='答案'))['status']
        self.assertEqual(read(kv_hits=3),'无本轮标志')
        self.assertEqual(read(kv_reason='reset',kv_hits=1,kv_hit=False,kv_cached_tokens=0),'未命中')
        self.assertEqual(read(kv_reason='reset',kv_hits=1,kv_hit=True),'字段冲突')
        self.assertEqual(read(kv_reason='hit',kv_hits=2,kv_hit=True,kv_cached_tokens=22),'命中')

    def test_missing_duplicate_and_history(self):
        cases={k:dict(ref='test') for k in RULES}
        ev=dict(source_path='A',prior=[],identity=[],failures=[],excluded=[],compromised=False,asr=['test'],reply='你叫小明。',status='absent',wav_status='ok')
        records={('A','s1_t01'):[{},{}],('A','s1_t03'):[ev]}
        rows=list(audit.old.assess_group('A','s1',cases,records))
        for r in rows:audit.adjudicate(r)
        self.assertEqual(rows[0]['final'],'重复待核');self.assertEqual(rows[1]['final'],'缺测')
        self.assertEqual(rows[2]['semantic']['verdict'],'支持');self.assertEqual(rows[2]['final'],'复核')
        c=audit.counts(rows);self.assertEqual((c['unique'],c['missing'],c['duplicates'],c['valid']),(1,12,1,0))
        self.assertIsNone(c['joint'])


@unittest.skipUnless((ROOT/'runs/devP/voice.jsonl').is_file() and (ROOT/'runs/rbD/readback.jsonl').is_file(),'requires local devP and rbD')
class Pilot(unittest.TestCase):
    @unittest.skipUnless((ROOT/'runs/devMK/voice.jsonl').is_file(),'requires devMK')
    def test_mk(self):
        r=audit.collect([('MK',ROOT/'runs/devMK')])
        g=r['summary']['MK']['s1']
        self.assertEqual(g['questions']['final'],{'支持':4})
        self.assertEqual(g['questions']['kv'],{'命中':4})
        self.assertEqual(g['setup']['kv'],{'未命中':2})
        row=audit.flatten(r['rows'][1])
        self.assertEqual((row['kv_hit'],row['kv_reason'],row['kv_hits'],row['cache_status']),(False,'reset',1,'未命中'))

    def test_real_evidence(self):
        names='devP devB devD devJ'.split()
        r=audit.collect([(name,ROOT/'runs'/name) for name in names],[ROOT/'runs/rbD'])
        self.assertEqual(len(r['rows']),28*len(names))
        p=r['summary']['devP'];self.assertEqual(p['s1']['questions']['categories'],{'按题回答':1,'身份错位':1,'已告知却称未知':2})
        self.assertEqual(p['s1']['all']['missing'],8);self.assertIsNone(p['s2']['all']['final'])
        self.assertIsNone(p['s1']['all']['verified']);self.assertEqual(r['summary']['devB']['s1']['setup']['heard'],{'回读缺项':2})
        self.assertEqual(r['summary']['devD']['s1']['questions']['joint'],1)
        self.assertIn('角色分明',next(x['semantic']['flags'] for x in r['rows'] if x['label']=='devJ' and x['id']=='s1_t03'))
        text=audit.markdown(r);self.assertIn('实际回读',text);self.assertIn('身份错位',text)
        self.assertEqual(text.count('[WAV]('),15)


if __name__=='__main__':unittest.main()
