"""Local-only structural and synthetic response tests, without sending the generated plan."""
import json
import os
import unittest
from unittest.mock import Mock
import recall_review as rr
from recall_review import candidate as c


class Review(unittest.TestCase):
    def setUp(self):
        self.addCleanup(os.chdir,os.getcwd())

    def test_review(self):
        raw=rr.load()
        paired,other,gain,loss,stats,user,tf,tt=rr.summarize(raw)
        self.assertEqual([len(x) for x in (paired,other,gain,loss,user)],[76,39,6,0,28])
        self.assertEqual([sum(r['label']=='对' and r['mode']==m for r in paired) for m in rr.MODES],[8,10,9,16])
        self.assertEqual([sum(r['auto'] and r['mode']==m for r in paired) for m in rr.MODES],[9,13,14,16])
        text=rr.render()
        rr.validate_links(text)
        self.assertEqual(sum(line.startswith('| [') for line in text.splitlines()),115)

    def test_prefix(self):
        for seed in (71,131,919):
            result=c.offline(seed)
            self.assertEqual((result['W'],result['WR'],result['T']),(16,16,0))
            self.assertEqual((result['requests'],result['scenarios']),(128,16))

    def test_isolation(self):
        docs={}
        for req,target in c.cases(71):
            value=req['body'].copy()
            prefix,*history=value.pop('messages')
            self.assertEqual(prefix['role'],'system')
            self.assertEqual(prefix['content'],c.rules.W+(c.ROLE_NOTE if req['arm']=='WR' else ''))
            value.pop('kv_session_id')
            key=(req['key'],req['turn'],req['mode'])
            self.assertEqual(docs.setdefault(key,(history,value)),(history,value))
        first={k:(a,b) for k,_,a,b in c.scenarios(71)}
        for key in ('person','revision','conflict','old-suggestion','quoted'):
            self.assertEqual(first[key+'-0'],first[key+'-1'][::-1])
        self.assertNotEqual(list(c.scenarios(71)),list(c.scenarios(131)))

    def test_audit(self):
        rows=[]
        total=0
        for req,_ in c.cases(71):
            hit=not req['body']['kv_reset']
            total+=int(hit)
            out=dict(text='合成',token_ids=[10],completion_tokens=1,last_sample=2,prompt_tokens=20*req['turn'],
                     kv_hits=total,kv_hit=hit,kv_cached_tokens=20 if hit else 0,kv_reason='hit' if hit else 'reset')
            rows.append(dict(**req,response=out))
        path=Mock()
        def evaluate():
            path.read_text.return_value='\n'.join(map(json.dumps,rows))
            return c.audit(path,71)
        good=evaluate()
        self.assertTrue(all(x['hit_count']==16 and not x['changed'] for x in good.values()))
        out=next(r['response'] for r in rows if r['response']['kv_hit'])
        out['last_sample']=3
        self.assertTrue(any(x['changed'] for x in evaluate().values()))
        out['kv_cached_tokens']=21
        with self.assertRaises(ValueError):evaluate()
        rows.pop()
        with self.assertRaises(ValueError):evaluate()


if __name__=='__main__':unittest.main(verbosity=2)
