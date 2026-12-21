"""Independent prompt-only KV differential at rolling and long suffix boundaries."""
import ast,os,hashlib,uuid,json,statistics,argparse
from pathlib import Path as P
from common import chat
from spoken_diff import load

def history_trim():
    src=P('apps/Z/gateway/session_orchestrator.py').read_text()
    method,=[n for n in ast.walk(ast.parse(src)) if isinstance(n,ast.FunctionDef) and n.name=='_trim_history_copy']
    method.decorator_list=[];ns={'os':os,'List':list,'Dict':dict}
    exec(compile(ast.Module(body=[method],type_ignores=[]),'trim','exec'),ns)
    return ns[method.name]

def plan():
    trim=history_trim();os.environ['GW_HISTORY_TURNS']='16'
    prompt=load('devMK','M')[0]
    for j,(name,place,day,new) in enumerate([('何平','西安','星期二','兰州'),('赵辰','武汉','星期五','长沙')]):
        city=place; hist=[dict(role='system',content=prompt)];prev=[]
        for i in range(1,22):
            question=f'帮我记住，我叫{name}，要去{place}，{day}出发。' if i==1 else ('刚才说的城市改成'+new+'，时间不变。' if i==12 else ['我叫什么？','去哪里？','什么时候出发？','一句话说目的地和出发时间。'][i%4])
            if i==12:city=new
            q='以下是我刚才记的乘车须知。'+('进站请提前准备身份证件，注意车次与站台变化，检票前保管好行李。'*({4:3,8:6,15:10}[i]))+'请只回答最后一个问题。'+question if i in (4,8,15) else question
            if i==18:hist=[hist[0]];q='重新开始。'+f'我叫{name}，想去{new}。'
            if i==20:hist=[dict(x) for x in hist];hist[1]['content']+='更正，目的地要改成南京。';city='南京'
            pending=trim(hist+[dict(role='user',content=q)])
            reason='reset' if i in (1,18) else ('hit' if len(pending)==len(prev)+2 and pending[:-2]==prev else 'history')
            body=dict(messages=pending,max_tokens=32,temperature=0.,top_k=20,top_p=.8,repetition_penalty=1.05,enable_thinking=False,stream=True)
            yield dict(session=j,turn=i,reason=reason,body=body)
            prev=pending
            ans=f'你叫{name}，目的地是{city}。'+(f'出发时间是{day}。' if i<18 else '')
            hist=trim(pending+[dict(role='assistant',content=ans)])

def ordered(cases):
    for g in (0,1):
        for cold in ([True,False] if not g else [False,True]):
            for c in cases:
                if c['session']==g:yield c,cold

def audit(cases,path):
    rows=list(map(json.loads,path.read_text().splitlines()));assert len(rows)==2*len(cases)
    pairs={};cache=0; old=None
    for (c,cold),row in zip(ordered(cases),rows):
        assert row['case']==c and row['cold']==cold
        v=row['out'];reason='reset' if cold else c['reason'];k=(c['session'],c['turn'])
        assert v['kv_reason']==reason and v['kv_hit']==(reason=='hit'),(k,reason,v['kv_reason'])
        assert len(v['token_ids'])==v['completion_tokens'] and type(v['last_sample'])==int
        if v['kv_hit']:assert 0<v['kv_cached_tokens']<=old;cache+=v['kv_cached_tokens']
        else:assert v['kv_cached_tokens']==0
        old=v['prompt_tokens'];pairs.setdefault(k,{})[cold]=v
    diffs=[];saved=[];tails=[];controls=[]
    for k,p in pairs.items():
        a,b=p[True],p[False]
        if any(a[x]!=b[x] for x in ('text','token_ids','last_sample','prompt_tokens')):diffs.append(list(k))
        if b['kv_hit']:
            saved.append(a['ttft_ms']-b['ttft_ms']);tails.append(b['prompt_tokens']-b['kv_cached_tokens'])
        else:controls.append((k,b['kv_reason']))
    print(json.dumps(dict(n=len(pairs),changes=diffs,n_hit=len(saved),cached=cache,uncached_controls=controls,hit_median_saved=statistics.median(saved),suffix_min_max=[min(tails),max(tails)],long_suffixes=sum(t>64 for t in tails),max_prompt=max(r['out']['prompt_tokens'] for r in rows))))
    return int(bool(diffs))

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--send',action='store_true');ap.add_argument('--audit',type=P);args=ap.parse_args()
    cases=list(plan());assert len(cases)==42
    print('requests',len(cases)*2,'sha',hashlib.sha256(json.dumps(cases,sort_keys=True).encode()).hexdigest(),flush=True)
    if args.send:
        root=P(os.environ['RUN_DIR']);assert json.loads((root/'invocation.json').read_text())['parts']=='llm'
        assert all(os.getenv('APXINF_LLM_KV_'+k)=='1' for k in ('DEBUG','REUSE','PROMPT_ONLY'))
        args.audit=root/'long.jsonl'
        with args.audit.open('x',buffering=1) as file:
            for c,cold in ordered(cases):
                if c['turn']==1:sid=uuid.uuid4().hex
                body=dict(c['body'],kv_session_id=sid,kv_turn=c['turn'],kv_reset=cold or c['reason']=='reset')
                print(json.dumps(dict(case=c,cold=cold,out=chat(os.environ['LLM_URL'],body)),ensure_ascii=False),file=file)
    if args.audit:raise SystemExit(audit(cases,args.audit))
