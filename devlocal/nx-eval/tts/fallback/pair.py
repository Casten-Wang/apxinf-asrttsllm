#!/usr/bin/env python3
"""Plan or run one guarded W23 fallback experiment. Default prints a local plan.

  ./tts/fallback/pair.py FB2Trial01                 # offline, writes nothing
  ./tts/fallback/pair.py FB2Trial01 --run           # one build + Off, On
  ./tts/fallback/pair.py FB2Trial02 --reuse FB2Trial01 --on-first --run
  ./tts/fallback/pair.py FB2Trial03 --build-only --run

Use a new tag for every run. --reuse checks a completed build with identical
payload and binary hash. It does not touch the Cargo or CUDA target. Run names
are <tag>Build (or Prep), <tag>Off and <tag>On. No default deployment changes.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import secrets
import shlex
import shutil
import subprocess
import sys
sys.dont_write_bytecode = True
from stage_pair import FLAG, GW, WORKER, HERE, NX, library, read, require, sha, tag, verify, write_new

ROOT = HERE.parents[1]
PAYLOAD = ('stage_pair.py','probe.py','build_fallback.sh','inputs.sha256','patched.sha256','native.patch','app_v2.patch')


def payload_text():
    return ''.join(f'{sha(HERE/p)}  {p}\n' for p in PAYLOAD)


def health(label):
    sys.path.insert(0,str(ROOT))
    from resources import summarize
    result = summarize(ROOT/'runs'/label)
    require(result['exit_ok'] and not result['safety_stop'] and result['min_available_MiB']>=2150 and
            result['extra_swap_MiB']<=64 and result['peak_C']<=85, 'bad guard evidence: '+label)
    return result


def receipt(source,payload):
    label = source+'Build'
    health(label)
    record = read(ROOT/'runs'/label/'build.json')
    require(record['payload']==payload and record['source']==source and record['lib']==str(library(NX,source))
            and re.fullmatch('[a-f0-9]{64}',record['sha256']), 'wrong independent build')
    return record


def evidence(folder,enabled,record,app):
    env = read(folder/'env.json')
    inv = read(folder/'invocation.json')
    hashes = read(folder/'sha.json')
    require(inv['parts']=='tts' and inv['arm']==folder.name and inv['app']==str(NX/'apps'/env['APP_VARIANT']), 'wrong invocation')
    require(hashes[record['lib']]==record['sha256'] and env['TTS_LIB_DIR']==str(Path(record['lib']).parent),'library changed')
    require(all(hashes[inv['app']+'/'+p]==app[p] for p in (GW,WORKER)),'app changed')
    require(sha(folder/'payload.sha256')==record['payload'], 'payload changed')
    require(env.pop(FLAG)==str(int(enabled)) and env['APXINF_TTS_ZH_ONSET']=='0' and env['TTS_RETRY_ABORT_MS']=='640', 'wrong switches')
    for key in ('RUN_DIR','LLM_PID_FILE'): env.pop(key)
    data = read(folder/'results.json')
    rows = data['rows']
    require(data['scope']=='gateway_clause' and len(rows)==len(data['texts'])==24 and
            [r['key'] for r in rows]==list(data['texts']), 'missing or reordered rows')
    for r in rows:
        f = folder/'pcm'/(r['key']+'_0.pcm')
        require(r['round']==0 and sha(f)==r['sha256'] and f.stat().st_size==2*r['samples']==2*sum(r['packet_samples']), 'PCM mismatch')
    log = (folder/'tts.log').read_text(errors='replace')
    ack = [r['key'] for r in rows if r['gateway'].get('onset_retry_v1')]
    changes = re.findall(r'\[tts-onset\] original=468 next=(\d+)',log)
    require(len(ack)==log.count('[q3tts] onset_retry_v1 same_text=1') and len(changes)<=len(ack) and
            all(int(n)<2048 and int(n)!=468 for n in changes) and (enabled or not ack), 'inconsistent retry evidence')
    # Only associate prefill codes when every attempt has exactly one, plus warmup.
    codes = list(map(int,re.findall(r'prefill code=(\d+)',log)))
    n = sum(r['gateway']['attempts'] for r in rows)
    aligned = len(codes)==1+n
    offset = 1
    for r in rows:
        end = offset+r['gateway']['attempts']
        r['prefill_codes'] = codes[offset:end] if aligned else None
        offset = end
    return env,data,dict(ack=ack,native_changes=changes,prefill_aligned=aligned,
                         failed=[r['key'] for r in rows if r['gateway']['failed']],
                         tail_cut=[r['key'] for r in rows if r['gateway']['tail_cut']],
                         silent=[r['key'] for r in rows if not r['active_ms']])


def compare(off,on):
    e0,d0,s0=off
    e1,d1,s1=on
    require(e0==e1 and d0['texts']==d1['texts'],'unmatched settings or texts')
    pairs, drift = [], []
    for a,b in zip(d0['rows'],d1['rows']):
        key = a['key']
        x,y = a['gateway'],b['gateway']
        require(key==b['key'] and x['candidates']==y['candidates'], 'unmatched primary '+key)
        same = a['sha256']==b['sha256']
        ack = bool(y.get('onset_retry_v1'))
        if not ack and (not same or x!=y): drift.append(key)
        pairs.append(dict(key=key,text=d0['texts'][key],primary=x['candidates'][0],same_pcm=same,ack=ack,
                          off=x,on=y,codes=[a['prefill_codes'],b['prefill_codes']],
                          active_packet_ms=[a['active_packet_ms'],b['active_packet_ms']],
                          active_ms=[a['active_ms'],b['active_ms']],total_ms=[a['total_ms'],b['total_ms']]))
    return dict(off=s0,on=s1,pairs=pairs,nontriggered_drift=drift,
                observed_native_change=bool(s1['native_changes']),
                note='计时截至网关输出，未含播放。触发、首码变化和发声均不能证明文本完整或音质改善。')


def preflight(name,setup):
    for label in (setup,name+'Off',name+'On'):
        for p in (ROOT/(label+'.log'),ROOT/'runs'/label):
            require(not p.exists() and not p.is_symlink(), 'choose a fresh label: '+str(p))
    require(not (HERE/name).exists(), 'already staged')


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('tag',type=tag)
    parser.add_argument('--run',action='store_true')
    parser.add_argument('--reuse',type=tag)
    parser.add_argument('--on-first',action='store_true')
    parser.add_argument('--build-only',action='store_true')
    args=parser.parse_args(argv)
    name=args.tag
    require(args.reuse!=name and not(args.build_only and args.reuse), 'reuse requires another completed build tag')
    source=args.reuse or name
    setup=name+('Prep' if args.reuse else 'Build')
    order=('On','Off') if args.on_first else ('Off','On')
    verify(ROOT,HERE/'inputs.sha256')
    verify(HERE,HERE/'release.sha256')
    preflight(name,setup)
    manifest=payload_text()
    digest=hashlib.sha256(manifest.encode()).hexdigest()
    expected=receipt(source,digest)['sha256'] if args.reuse else 'new'
    bundle=HERE/name/('payload'+secrets.token_hex(8))
    rel=bundle.relative_to(ROOT).as_posix()
    if args.run:
        bundle.parent.mkdir()
        bundle.mkdir()
        for p in PAYLOAD: shutil.copyfile(HERE/p,bundle/p)
        (bundle/'payload.sha256').write_text(manifest)
        verify(bundle,bundle/'payload.sha256')
    def command(*cmd):
        print(shlex.join(cmd),flush=True)
        if args.run: subprocess.run(cmd,cwd=ROOT,check=True)
    command('./nx.sh','put',rel)
    command('./bench.sh','W23',setup,'none',f'{rel}/stage_pair.py {name} {source} {digest} {expected}')
    if args.run:
        health(setup)
        record=receipt(source,digest)
        pair=read(ROOT/'runs'/setup/'pair.json')
        require(pair['build']==record and pair['arms']==[name+'Off',name+'On'], 'staging evidence mismatch')
        expected=record['sha256']
    if args.build_only:return
    stats, arms = {}, {}
    for suffix in order:
        label=name+suffix
        command('./bench.sh',label,label,'tts',f'{rel}/probe.py {name} {source} {suffix} {digest} {expected if expected!="new" else "BUILD_SHA256"}')
        if args.run:
            stats[suffix]=health(label)
            arms[suffix]=evidence(ROOT/'runs'/label,suffix=='On',record,pair['app'])
    if args.run:
        result=compare(arms['Off'],arms['On'])
        write_new(bundle.parent/'comparison.json',dict(**result,build=record,resources=stats,order=order))
        print(bundle.parent/'comparison.json',result['on'], 'nontriggered drift',result['nontriggered_drift'])
        require(not result['nontriggered_drift'] and result['observed_native_change'], 'drift or no native code change, inspect comparison.json')
    else:
        print('LOCAL PLAN ONLY. No file transfer, build or run.')


if __name__=='__main__':
    main()
