"""Cross two actual gateway histories with two system prompts, with and without reuse."""
import argparse, ast, os, json, hashlib, uuid, statistics
from pathlib import Path as P
from common import chat

def sha(b):return hashlib.sha256(b).hexdigest()

def load(run,variant):
    root=P('runs',run);inv=json.loads((root/'invocation.json').read_text());env=json.loads((root/'env.json').read_text())
    assert P(inv['app']).name==variant and env['GW_LLM_TEMPERATURE']=='0'
    gw=P('gateway/session_orchestrator.py');src=P('apps',variant,gw).read_bytes()
    assert sha(src)==json.loads((root/'sha.json').read_text())[str(P(inv['app'],gw))]
    tree=ast.parse(src);prompt=next(ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign) and getattr(n.targets[0],'id','')=='DEFAULT_SYSTEM_PROMPT')
    if variant=='M':
        assert env['GW_VOICE_BRIEF']=='1'
        prompt+=next(ast.literal_eval(n.value) for n in ast.walk(tree) if isinstance(n,ast.AugAssign) and getattr(n.target,'id','')=='system_prompt')
    else:
        assert env['GW_SPEECH_STYLE']=='1' and env['GW_VOICE_BRIEF']=='0'
        prompt,=[n.value.value for n in ast.walk(tree) if isinstance(n,ast.Assign) and getattr(n.targets[0],'id','')=='system_prompt' and isinstance(n.value,ast.Constant)]
    rows=[r for r in map(json.loads,(root/'voice.jsonl').read_text().splitlines()) if r['group']=='s1']
    assert [r['id'] for r in rows]==[f's1_t{i:02d}' for i in range(1,7)]
    for r in rows:
        assert r['replies']==len(r['asr'])==1 and not (r['multi_epoch'] or r['error'] or r['compromised'] or r['metrics'].get('history_uncommitted'))
        assert all(not (e['failed'] or e['tail_cut']) for _,e in r['events'] if e['type']=='tts_clause')
    return prompt,rows

def plan():
    src={v:load(r,v) for r,v in [('devMK','M'),('devP','P')]}
    assert [(r['sha256'],r['asr']) for r in src['M'][1]]==[(r['sha256'],r['asr']) for r in src['P'][1]]
    for j,(h,p) in enumerate(['MM','MP','PP','PM']):
        for mode in (['cold','reuse'] if j%2==0 else ['reuse','cold']):
            hist=[dict(role='system',content=src[p][0])]
            for i,r in enumerate(src[h][1],1):
                hist.append(dict(role='user',content=r['asr'][0]))
                body=dict(messages=hist.copy(),max_tokens=256,temperature=0.,top_k=20,top_p=.8,repetition_penalty=1.05,enable_thinking=False,stream=True)
                yield dict(history=h,prompt=p,mode=mode,turn=i,body=body,source=r['reply'],usage=r['metrics']['llm_usage'],fact=['','','小明','北京','芒果','香菜'][i-1])
                hist.append(dict(role='assistant',content=r['reply']))

def audit(file,items):
    rows=list(map(json.loads,file.read_text().splitlines()));assert len(items)==len(rows)==48
    for r,c in zip(rows,items):
        assert r['case']==c
        u=r['out'];hit=c['mode']=='reuse' and c['turn']>1
        assert u['kv_hit']==hit and bool(u['kv_cached_tokens'])==hit and u['token_ids'] and u['completion_tokens']<256
        if c['history']==c['prompt']:assert c['usage']['prompt_tokens']==u['prompt_tokens']
    for pair in ['MM','MP','PP','PM']:
        def take(mode):return [r['out'] for r in rows if r['case']['history']+r['case']['prompt']==pair and r['case']['mode']==mode]
        a,b=take('cold'),take('reuse');assert len(a)==len(b)==6
        print(pair,'ID match',sum(all(x[k]==y[k] for k in ('text','token_ids','last_sample','prompt_tokens')) for x,y in zip(a,b)))
        for group in (a,b):
            print('median ms',round(statistics.median(x['ttft_ms'] for x in group[1:]),2),'facts',sum(t in r['text'] for t,r in zip(['小明','北京','芒果','香菜'],group[2:])),[x['text'] for x in group[2:]])

if __name__=='__main__':
    parser=argparse.ArgumentParser();g=parser.add_mutually_exclusive_group();g.add_argument('--send',action='store_true');g.add_argument('--audit',type=P);a=parser.parse_args()
    items=list(plan());print('plan',len(items),sha(json.dumps(items,sort_keys=True).encode()),flush=True)
    if a.send:
        root=P(os.environ['RUN_DIR']);assert json.loads((root/'invocation.json').read_text())['parts']=='llm'
        assert os.environ['APXINF_LLM_KV_REUSE']==os.environ['APXINF_LLM_KV_DEBUG']=='1'
        a.audit=root/'spoken.jsonl'
        with a.audit.open('x') as out:
            for c in items:
                if c['turn']==1:sid=uuid.uuid4().hex
                body=dict(c['body'],kv_session_id=sid,kv_turn=c['turn'],kv_reset=c['turn']==1 or c['mode']=='cold')
                print(json.dumps(dict(case=c,out=chat(os.environ['LLM_URL'],body)),ensure_ascii=False),file=out,flush=True)
    if a.audit:audit(a.audit,items)
