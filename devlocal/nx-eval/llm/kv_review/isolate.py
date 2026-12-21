#!/usr/bin/env python3
"""Isolate prompt-only reuse without rebuilding KU. No requests unless --send is set."""
import argparse
import json
import os
from pathlib import Path
import uuid
from audit import check, common, identity
import kv_diff

TARGETS=('outing-4','outing-5','outing-7','outing-8','outing-12','birthday-8','birthday-9')


def fixtures():
    return {r['topic']+'-'+str(r['turn']): (r,body) for r,body in common.requests_for_test()}


def plan(all_cases, targets, chain):
    for name in targets:
        row, body=all_cases[name]
        turn=row['turn']
        check(turn>1,'target must be a continuation')
        for arm in (['cold','direct','chain'] if chain and turn>2 else ['cold','direct']):
            sid=uuid.uuid4().hex
            start={'cold':turn,'direct':turn-1,'chain':1}[arm]
            for step in range(start, turn+1):
                _, req=all_cases[row['topic']+'-'+str(step)]
                req=dict(req, kv_session_id=sid, kv_reset=(step==start))
                if step<turn:
                    # One sampled token, no forward of that token. Next history is fixed separately.
                    req['max_tokens']=1
                yield name, arm, step==turn, req


def replay(requests, call):
    summary, rows={},[]
    previous=None
    for name,arm,target,req in requests:
        got=call(req)
        result=identity(got)
        u=got['usage']
        seed=req['kv_reset']
        n=u['prompt_tokens']
        check(u['kv_hit'] is (not seed) and u['kv_reason']==('reset' if seed else 'hit'),name+' cache status')
        check(u['kv_cached_tokens']==(0 if seed else previous) and n>u['kv_cached_tokens'],name+' unexpected cut')
        previous=n
        if not target:
            check(u['completion_tokens']==1 and result[1]==[result[2]],name+' expected one unforwarded sample')
        else:
            case=summary.setdefault(name,{})
            if arm=='cold':
                ref=result
                original=req['messages']
            check(req['messages']==original and n==ref[3],name+' unequal fixed prompt')
            case[arm]=dict(exact=result==ref,cached=u['kv_cached_tokens'],prompt_tokens=n,ttft_ms=u['ttft_ms'])
        rows.append(dict(name=name,arm=arm,target=target,request=req,response=got))
    return dict(rows=rows,summary=summary,complete=True,
                exact=all(s['exact'] for v in summary.values() for s in v.values()))


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('targets',nargs='*',default=TARGETS)
    ap.add_argument('--chain',action='store_true',help='also seed every earlier turn with max_tokens=1')
    ap.add_argument('--send',action='store_true',help='run under guard with KU or KUP')
    args=ap.parse_args()
    check(len(set(args.targets))==len(args.targets),'duplicate targets')
    requests=list(plan(fixtures(),args.targets,args.chain))
    print('targets',list(args.targets),'requests',len(requests),flush=True)
    if not args.send:
        return 0
    for flag in ('APXINF_LLM_KV_DEBUG','APXINF_LLM_KV_REUSE','APXINF_MINICPM5_PREFILL_LIVE_BUCKETS'):
        check(os.environ.get(flag)=='1','requires '+flag+'=1')
    dest=Path(os.environ['RUN_DIR'])/'isolated.json'
    args.host,args.port,args.timeout='127.0.0.1',18402,90
    with dest.open('x') as f:
        report=replay(requests,lambda body:kv_diff.send(args,body))
        json.dump(report,f,ensure_ascii=False,indent=2)
    print(json.dumps(report['summary'],ensure_ascii=False))
    return 0 if report['exact'] else 1


if __name__=='__main__':
    raise SystemExit(main())
