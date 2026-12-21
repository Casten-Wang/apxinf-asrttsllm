#!/usr/bin/env python3
"""Build a local launch command, run only under the KUP guard, or audit the returned run."""
import argparse
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import sys
import time

sys.dont_write_bytecode=True
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
ENTRY='llm/kv_review/recall_guard.py'
SOURCES=(ENTRY,'llm/kv_review/recall_candidate.py','llm/kv_review/audit.py',
         'llm/common.py','llm/history_probe.py','llm/recall_modes.py','llm/style/rules.py')
SENSOR=Path('/sys/class/thermal/thermal_zone8/temp')
ENDPOINT='http://127.0.0.1:18402'
FLAGS={'APXINF_LLM_KV_DEBUG':'1','APXINF_LLM_KV_PROMPT_ONLY':'1','APXINF_LLM_KV_REUSE':'1',
       'APXINF_MINICPM5_PREFILL_LIVE_BUCKETS':'1','LLM_URL':ENDPOINT}


def check(ok,msg):
    if not ok:raise ValueError(msg)


def read(path):
    return json.loads(path.read_text())


def digest(obj):
    return sha256(json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()


def prepare(seed):
    sys.path[:0]=[str(HERE),str(HERE.parent)]
    import recall_candidate as candidate
    import common,history_probe,recall_modes,audit
    modules=(candidate,audit,common,history_probe,recall_modes,recall_modes.rules)
    for mod,rel in zip(modules,SOURCES[1:]):
        check(Path(mod.__file__).resolve()==ROOT/rel,'unexpected import '+rel)
    plan=[row for row,_ in candidate.cases(seed)]
    stats=candidate.offline(seed)
    check(len(plan)==stats['requests']==128 and stats['continuations_per_arm']==16,'unexpected plan size')
    manifest=dict(seed=seed,plan_sha256=digest(plan),offline=stats,
                  sources={rel:sha256((ROOT/rel).read_bytes()).hexdigest() for rel in SOURCES})
    return manifest,plan


def command(manifest):
    return f"{ENTRY} --seed {manifest['seed']} --send {digest(manifest)}"


def validate_meta(run,manifest,live=False):
    inv,env,hashes=[read(run/(k+'.json')) for k in ('invocation','env','sha')]
    check(inv['arm']=='KUP' and inv['parts']=='llm' and inv['commands']==[command(manifest)],'need exact sole KUP guard command')
    check(all(env.get(k)==v for k,v in FLAGS.items()),'unexpected KUP config')
    board_root=Path(env['RUN_DIR']).parents[1]
    check(Path(env['RUN_DIR'])==board_root/'runs'/run.name,'run label mismatch')
    if live:
        check(ROOT==board_root==Path.cwd() and run==Path(env['RUN_DIR']),'guard root mismatch')
        check(all(os.environ.get(k)==v for k,v in FLAGS.items()), 'live configuration mismatch')
    for rel,value in manifest['sources'].items():
        # guard.py only enumerates direct children under llm/. The launch digest covers deeper files.
        if len(Path(rel).parts)==2 or str(board_root/rel) in hashes:
            check(hashes.get(str(board_root/rel))==value, 'guard hash mismatch '+rel)
    binary=hashes.get(env['LLM_BIN'],'')
    check(len(binary)==64 and all(c in '0123456789abcdef' for c in binary),'missing binary digest')
    check(env['LLM_BIN']==read(ROOT/'KUP.json')['LLM_BIN'],'unexpected KUP binary path')
    check(hashes.get(str(board_root/'KUP.json'))==sha256((ROOT/'KUP.json').read_bytes()).hexdigest(),'KUP config mismatch')
    return dict(binary=hashes[env['LLM_BIN']],model_dir=env['LLM_MODEL_DIR'])


def admit(sensor,clock=time.monotonic,pause=time.sleep):
    start=clock()
    before=current=int(sensor.read_text())
    while 77000<current<84000 and clock()-start<90:
        pause(.5)
        current=int(sensor.read_text())
    elapsed=clock()-start
    check(10000<=current<=77000 and elapsed<=90, f'thermal stop {current} mC after {elapsed:.3f}s')
    return dict(before_mC=before,start_mC=current,wait_s=elapsed)


def evidence(u,p,i,count,old):
    from audit import identity
    identity(u)
    hit=not p['body']['kv_reset']
    count+=int(hit)
    check(all(type(u[k]) is int for k in ('kv_hits','kv_cached_tokens','completion_tokens','prompt_tokens')) and
          u['kv_hits']==count and u['prompt_tokens']>0, f'counter/length at {i}')
    check(all(type(u[k]) in (float,int) and math.isfinite(u[k]) and u[k]>0 for k in ('ttft_ms','total_ms')) and
          u['ttft_ms']<=u['total_ms'],f'invalid timing at {i}')
    check(u['kv_hit'] is hit and u['kv_reason']==('hit' if hit else 'reset'),f'wrong KV path at {i}')
    cut=u['kv_cached_tokens']
    check((0<cut<=old and cut<u['prompt_tokens']) if hit else cut==0,f'bad cache cap at {i}')
    return count,u['prompt_tokens']


def record(run,manifest,plan,call,gate):
    # Preserve even partial data and never overwrite an existing experiment.
    count=old=0
    with (run/'recall_manifest.json').open('x') as fout:
        json.dump(manifest,fout,indent=2)
    with (run/'thermal.jsonl').open('x',buffering=1) as thermal,(run/'recall_wr.jsonl').open('x',buffering=1) as out:
        for i,row in enumerate(plan,1):
            marker=dict(index=i,body_sha256=digest(row['body']))
            entry=gate()
            print(json.dumps(dict(**entry,**marker)),file=thermal)
            u=call(ENDPOINT,row['body'])
            print(json.dumps(dict(**row,response=u),ensure_ascii=False),file=out)
            count,old=evidence(u,row,i,count,old)
            if i%16==0:print('recorded',i,flush=True)


def verify(run,manifest,plan):
    from recall_candidate import audit
    meta=validate_meta(run,manifest)
    check(read(run/'recall_manifest.json')==manifest,'source or plan digest changed')
    file=run/'recall_wr.jsonl'
    thermal=[json.loads(s) for s in (run/'thermal.jsonl').read_text().splitlines()]
    rows=[json.loads(s) for s in file.read_text().splitlines()]
    check(len(thermal)==len(rows)==len(plan),'missing or extra records')
    count=old=0
    by_arm={arm:[] for arm in ('W','WR')}
    for i,(t,row,p) in enumerate(zip(thermal,rows,plan),1):
        check(t['index']==i and t['body_sha256']==digest(p['body']) and 10000<=t['before_mC']<84000 and
              10000<=t['start_mC']<=77000 and 0<=t['wait_s']<=90, f'bad thermal record {i}')
        u=row['response']
        count,current=evidence(u,p,i,count,old)
        if u['kv_hit']:
            by_arm[p['arm']].append(dict(line=i,case=p['key'],turn=p['turn'],old_prompt=old,
                                         cached=u['kv_cached_tokens'],prompt=u['prompt_tokens']))
        old=current
    results=audit(file,manifest['seed'])
    for arm,hits in by_arm.items():
        r=results[arm]
        check(r['pairs']==32 and r['hit_count']==len(hits)==16,'pair count')
        r.update(cached=sum(h['cached'] for h in hits),full_old_prefix=sum(h['cached']==h['old_prompt'] for h in hits),
                 hit_rows=hits,hit_changes=[k for k in r['changed'] if k[1]>1])
    return dict(**meta,arms=results,requests=len(rows),hits=count,max_admission_mC=max(t['start_mC'] for t in thermal),
                wait_s=round(sum(t['wait_s'] for t in thermal),3),all_exact=not any(r['changed'] for r in results.values()))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--command',action='store_true',help='Print one local command argument for nx.sh run')
    group.add_argument('--verify',type=Path,help='Audit the returned directory, without inference')
    group.add_argument('--send',metavar='DIGEST',help='KUP guard only')
    parser.add_argument('--seed',type=int,default=71)
    opt=parser.parse_args()
    manifest,plan=prepare(opt.seed)
    if opt.command:
        print(command(manifest))
        return
    if opt.send is not None:
        check(opt.send==digest(manifest),'source or request mismatch')
        run=Path(os.environ['RUN_DIR']).resolve()
        validate_meta(run,manifest,live=True)
        import common
        record(run,manifest,plan,common.chat,lambda:admit(SENSOR))
    else:
        run=opt.verify.resolve()
    report=verify(run,manifest,plan)
    if opt.send is not None:
        with (run/'recall_check.json').open('x') as output:
            json.dump(report,output,ensure_ascii=False,indent=2)
        print('requests',report['requests'],'hits',report['hits'],'exact',report['all_exact'])
    else:
        print(json.dumps(report,ensure_ascii=False,indent=2))
    if not report['all_exact']:raise SystemExit(1)


if __name__=='__main__':main()
