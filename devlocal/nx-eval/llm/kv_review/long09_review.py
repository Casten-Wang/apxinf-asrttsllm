#!/usr/bin/env python3
"""Independent offline audit. Rebuild the actual long plan from paired rows and the launch digest."""
from collections import Counter
import csv
from hashlib import sha256
import json
import math
from pathlib import Path
import re
from statistics import median

ROOT=Path(__file__).resolve().parents[2]
RUN=ROOT/'runs'


def require(ok,msg):
    if not ok:raise ValueError(msg)


def load(path):return json.loads(path.read_text())
def rows(path):return [json.loads(s) for s in path.read_text().splitlines()]
def hashfile(p):return sha256(p.read_bytes()).hexdigest()
def number(x):return type(x) in (int,float) and math.isfinite(x)


def inventory(path,required):
    env,inv,sha=[load(path/f'{s}.json') for s in ('env','invocation','sha')]
    remote=Path(env['RUN_DIR']).parents[1]
    require(Path(env['RUN_DIR'])==remote/'runs'/path.name,'label/path')
    for f in required:
        require(hashfile(ROOT/f)==sha.get(str(remote/f)),f'source mismatch {f}')
    binary=sha[env['LLM_BIN']]
    log=(path/'llm.log').read_text()
    require(re.fullmatch('[0-9a-f]{64}',binary) and log.count('listening on '+env['LLM_URL'])==1 and
            env['LLM_MODEL_DIR'] in log and 'precision=W8A8' in log,'server identity/log')
    return env,inv,binary


def cache(u):
    """Validate all-or-none KV telemetry. A missing report is not a reset."""
    keys=('kv_hit','kv_hits','kv_reason','kv_cached_tokens')
    if not any(k in u for k in keys):return None
    require(all(k in u for k in keys),'partial telemetry')
    h,n,r,c=[u[k] for k in keys]
    require(type(h) is bool and type(n) is int and n>=int(h) and type(c) is int and
            type(u['prompt_tokens']) is int and 0<=c<u['prompt_tokens'] and isinstance(r,str) and r and
            h==(r=='hit')==(c>0),'invalid KV fields')
    return h


def compare(data,plan_hash,eos):
    require(len(data)==84,'need 84 requests')
    pairs={}
    capped=[]
    non_eos=[]
    old=count=0
    for i,row in enumerate(data):
        s=i//42
        t=i%21+1
        cold=(i//21 in (0,3))
        c,u=row['case'],row['out']
        b=c['body']
        msg=b['messages']
        require((c['session'],c['turn'])==(s,t) and row['cold'] is cold and b['max_tokens']==32,'order')
        require(len(msg)<=33 and [m['role'] for m in msg]==['system']+['user','assistant']*(len(msg)//2-1)+['user'],'roles')
        if t in (1,18):
            require(len(msg)==2,'session reset')
            reason='reset'
        else:
            prev=data[i-1]['case']['body']['messages']
            reason='hit' if msg[:-2]==prev else 'history'
            if t==17:require(msg[1:-2]==prev[3:],'rolling window')
            if t==20:require(msg[1]!=prev[1] and msg[2:-2]==prev[2:],'edited input')
        require(reason==c['reason'] and (reason=='history')==(t in (17,20)),'history classification')
        hit=cache(u)
        count+=int(not cold and reason=='hit')
        require(u['kv_reason']==('reset' if cold else reason) and hit is not None and u['kv_hits']==count and
                u['kv_cached_tokens']<=old,'reason/counter/cap')
        old=u['prompt_tokens']
        n=u['completion_tokens']
        require(u['text'] and '�' not in u['text'] and type(n) is int and 0<n<=32 and
                len(u['token_ids'])==n and all(type(x) is int and x>=0 for x in u['token_ids']+[u['last_sample']]),'token evidence')
        if n==32:
            capped.append(i+1)
            if u['last_sample'] not in eos:non_eos.append((i+1,u['last_sample']))
        else:require(u['last_sample'] in eos,'unknown completion boundary')
        for prefix in ('','server_'):
            a,b=u[prefix+'ttft_ms'],u[prefix+'total_ms']
            require(number(a) and number(b) and 0<a<=b,'timing')
        pairs.setdefault((s,t),{})[cold]=(i+1,c,u)
    plan=[p[True][1] for p in pairs.values()]
    require(sha256(json.dumps(plan,sort_keys=True).encode()).hexdigest()==plan_hash,'launch plan hash')
    details=[]
    for (s,t),p in pairs.items():
        (i,c,a),(j,d,b)=p[True],p[False]
        require(c==d,'paired request mismatch')
        same=all(a[k]==b[k] for k in ('text','token_ids','last_sample','prompt_tokens','completion_tokens'))
        details.append(dict(session=s,turn=t,cold_line=i,reuse_line=j,reason=b['kv_reason'],same=same,
                            prompt=b['prompt_tokens'],cached=b['kv_cached_tokens'],tail=b['prompt_tokens']-b['kv_cached_tokens'],
                            cold_ms=a['ttft_ms'],reuse_ms=b['ttft_ms'],saved_ms=a['ttft_ms']-b['ttft_ms'],
                            total_saved_ms=a['total_ms']-b['total_ms'],server_saved_ms=a['server_ttft_ms']-b['server_ttft_ms']))
    hits=[d for d in details if d['reason']=='hit']
    def stats(group):
        return dict(n=len(group),faster=sum(d['saved_ms']>0 for d in group),
                    **{k:round(median(d[k] for d in group),2) for k in ('cold_ms','reuse_ms','saved_ms','total_saved_ms','server_saved_ms')})
    return dict(pairs=len(pairs),exact=sum(d['same'] for d in details),changes=[d for d in details if not d['same']],
                reasons=dict(Counter(d['reason'] for d in details)),hits=len(hits),hit_exact=sum(d['same'] for d in hits),
                cached=sum(d['cached'] for d in hits),hit_prompt=sum(d['prompt'] for d in hits),
                full=sum(d['cached']==data[d['reuse_line']-2]['out']['prompt_tokens'] for d in hits),
                max_prompt=max(d['prompt'] for d in details),min_tail=min(d['tail'] for d in hits),max_tail=max(d['tail'] for d in hits),
                long_tail=sum(d['tail']>64 for d in hits),capped_lines=capped,capped_non_eos=non_eos,timings=stats(hits),
                by_session=[stats([d for d in hits if d['session']==s]) for s in range(2)],details=details)


def audit():
    path=RUN/'long09'
    env,inv,binary=inventory(path,['KUP.json','llm/common.py','llm/long_kv.py','llm/long_paced.py','llm/spoken_diff.py'])
    require((inv['arm'],inv['parts'],inv['commands'])==('KUP','llm',['llm/long_paced.py --send']) and
            all(env['APXINF_LLM_KV_'+k]=='1' for k in ('DEBUG','REUSE','PROMPT_ONLY')),'KUP invocation')
    log=(ROOT/'long09.log').read_text()
    require(log.count('[EXIT] exit_code=0')==1 and "reaped ['llm', 'probe']" in log,'unclean termination')
    plan_hash,=re.findall(r'^requests 84 sha ([0-9a-f]{64})$',log,re.M)
    eos=json.loads(re.search(r'eos=(\[.*?\])',(path/'llm.log').read_text())[1])
    result=compare(rows(path/'long.jsonl'),plan_hash,eos)
    admissions=rows(path/'thermal.jsonl')
    require(len(admissions)==84 and all(10000<=a['before_mC']<84000 and 10000<=a['start_mC']<=77000 and
            0<=a['wait_s']<=90.5 for a in admissions),'admission')
    samples=list(csv.DictReader((path/'memory.tsv').read_text().splitlines(),delimiter='\t'))
    result.update(binary=binary,plan_sha256=plan_hash,archive_sha256=hashfile(path/'long.jsonl'),
                  peak_mC=max(int(x['temp_mC']) for x in samples),min_available_MiB=min(int(x['avail_kib']) for x in samples)//1024,
                  max_admit_mC=max(a['start_mC'] for a in admissions),cooled=sum(a['before_mC']>77000 for a in admissions),
                  wait_s=round(sum(a['wait_s'] for a in admissions),3))
    return result


if __name__=='__main__':
    result=audit()
    print(json.dumps(result,indent=2))
    raise SystemExit(int(bool(result['changes'])))
