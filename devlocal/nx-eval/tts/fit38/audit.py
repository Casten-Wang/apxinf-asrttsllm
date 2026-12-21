"""Verify local six-turn F32 or F32/F37 archives. No inference or network."""
import argparse
import ast
import contextlib
import io
import json
import math
import os
from pathlib import Path
import re
import sys
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from integration37 import quiet
from tts.continuity27 import audit as prior
from tts.continuity27.audit import need, sha


def replay_methods(env):
    """Extract only text helpers from the source authenticated by quiet.verify."""
    app = ROOT/'apps'/env['APP_VARIANT']/'gateway'
    ns = {'re':re, 'os':SimpleNamespace(environ=env, getenv=env.get)}
    splitter = app/'clause_splitter.py'
    exec(compile(splitter.read_text(),str(splitter),'exec'),ns)
    ns['os'] = SimpleNamespace(environ=env, getenv=env.get)
    gateway = app/'session_orchestrator.py'
    tree = ast.parse(gateway.read_text())
    cls = next(x for x in tree.body if isinstance(x,ast.ClassDef) and x.name=='VoiceSession')
    names = {'_make_clause_splitter','_tts_sanitize_text','_tts_clause_base','_tts_punct_clean',
             '_tts_terminal_safe','_tts_clause_text','_tts_clause_candidates','_tts_robust_clean_text',
             '_tts_robust_candidates'}
    cls.body = [x for x in cls.body if getattr(x,'name',None) in names]
    need(len(cls.body)==len(names),'gateway helper drift')
    tree.body = ast.parse('from __future__ import annotations').body+[cls]
    exec(compile(tree,str(gateway),'exec'),ns)
    return ns['VoiceSession']()


def candidates(session, raw, clauses):
    ds = [e for _,e in raw['events'] if e['type']=='llm_delta']
    need(ds and ''.join(d['delta'] for d in ds)==raw['reply'],'delta mismatch')
    if ds[0].get('llm_generated') is False:
        need(len(ds)==1,'local delta count')
        parts = [ds[0]['delta']]
    else:
        split = session._make_clause_splitter()
        parts = [part for d in ds for part in split.feed(d['delta'])]
        final = split.flush()
        if final: parts.append(final)
    need(parts==[c['text'] for c in clauses], 'clause replay mismatch')
    for c,part in zip(clauses,parts):
        c['options'] = session._tts_robust_candidates(part)
        need(1<=c['attempts']<=len(c['options']), 'candidate count')


def worker(text):
    lines = text.splitlines()
    starts = [i for i,s in enumerate(lines) if s.startswith('[q3tts] listening on ')]
    need(len(starts)==1,'worker startup')
    calls=[]
    markers=[]
    for line,s in enumerate(lines[starts[0]+1:],starts[0]+2):
        if s.startswith('[qwen3-tts] prefill code='): markers.append('prefill')
        if s.startswith('[qwen3-tts] frame0 codes:'): markers.append('frame0')
        if s.startswith('[qwen3-tts] prompt='): markers.append('timing')
        if '[q3tts]' not in s: continue
        if s.startswith('[q3tts] WARNING no EOS:'):
            markers.append('warning')
            continue
        stop = re.fullmatch(r'\[q3tts\] gateway stop=(no-onset|quiet-first-400|stall) chunks=(\d+) total=(\d+\.\d)ms',s)
        ok = re.fullmatch(r'\[q3tts\] text=(.+) chunks=(\d+) first=(\d+\.\d)ms total=(\d+\.\d)ms complete=(True|False)',s)
        if stop:
            reason,n,total=stop.groups()
            need(markers==['prefill','frame0'],'unexpected stop markers')
            if reason!='stall': need(int(n)==(2 if reason=='quiet-first-400' else 3),'stop chunk count')
            call = dict(reason=reason)
        elif ok:
            prefix,n,first,total,complete=ok.groups()
            need(markers==['prefill','frame0','timing']+(['warning'] if complete=='False' else []),'worker completion markers')
            need(0<float(first)<=float(total),'worker first')
            call = dict(reason='complete' if complete=='True' else 'incomplete',
                        prefix=ast.literal_eval(prefix), first_ms=float(first))
        else:
            raise ValueError(f'unrecognized worker record at {line}')
        need(int(n)>0 and 0<float(total)<120000, 'worker timing')
        calls.append(dict(**call,line=line,chunks=int(n),total_ms=float(total)))
        markers=[]
    need(calls and not markers,'unfinished worker request')
    return calls


def bind(clause,calls,arm):
    opts=clause['options']
    n=clause['attempts']
    need(len(calls)==n,'worker call count')
    need(not (clause['failed'] and clause['tail_cut']), 'inconsistent outcome')
    need(clause['failed']==(clause['audio_ms']==0),'failure/PCM mismatch')
    gw = []
    for i,call in enumerate(calls,1):
        text=opts[i-1]
        reason=call['reason']
        retry=i<n
        if reason=='quiet-first-400':
            need(arm=='F37' and i==1 and retry and len(opts)>1 and call['chunks']==2,'invalid quiet-first-400')
        if reason in ('no-onset','quiet-first-400'):
            need(retry or clause['failed'], 'no-onset emitted PCM')
        if 'prefix' in call:
            need(call['prefix']==text.strip()[:24],'worker text mismatch')
        if not retry and not clause['failed']:
            need((reason=='complete') == (not clause['tail_cut']), 'worker tail status')
        idx=clause['index']
        note=f'clause={idx} attempt={i}/{len(opts)} text={text!r}'
        if retry: gw.append('[gw-tts] retry '+note+' (no speech onset)')
        elif clause['tail_cut']: gw.append('[gw-tts] tail-cut '+note)
        elif clause['failed']:
            need(i==len(opts),'incomplete retry chain')
            gw.append(f"[gw-tts] FAILED clause={idx} attempts={i} text={text!r} ({clause['error']})")
    need(gw==[g['message'] for g in clause['log']],'gateway retry detail mismatch')
    overhead=clause['tts_ms']-sum(c['total_ms'] for c in calls)
    need(-.1*n<=overhead<100,'worker timing vs gateway')
    clause.update(worker=calls,worker_overhead_ms=overhead,quiet_hit=calls[0]['reason']=='quiet-first-400',
                  retry_ms=sum(x['total_ms'] for x in calls[:-1]))


def reconcile(folder,rows,arm):
    need(prior.logs(folder,rows)=='matched','gateway connection or event order')
    lines=(folder/'gw.log').read_text().splitlines()
    need([n for n,s in enumerate(lines,1) if '[gw-tts]' in s] ==
         [g['line'] for r in rows for c in r['clauses'] for g in c['log']], 'unmapped gateway event')
    calls=worker((folder/'tts.log').read_text())
    pos=0
    for row in rows:
        for c in row['clauses']:
            end=pos+c['attempts']
            bind(c,calls[pos:end],arm)
            pos=end
    need(pos==len(calls),'unmapped worker calls')


def totals(rows):
    cs=[c for row in rows for c in row['clauses']]
    gaps=[g for row in rows for g in row['timing']['gaps'] if g['active']]
    return dict(turns=len(rows),clauses=len(cs),attempts=sum(c['attempts'] for c in cs),
                retries=sum(c['attempts']-1 for c in cs),retry_worker_ms=sum(c['retry_ms'] for c in cs),
                failures=sum(c['failed'] for c in cs),tail_cuts=sum(c['tail_cut'] for c in cs),
                quiet_hits=sum(c['quiet_hit'] for c in cs),gaps=len(gaps),
                over300=sum(g['gap_ms']>300 for g in gaps),
                retry_boundary_ms=sum(c['boundary_ms'] for c in cs if c['attempts']>1),
                total_ms=sum(g['gap_ms'] for g in gaps),
                **{k+'_ms':sum(g['gap_ms'] for g in gaps if g['kind']==k) for k in ('first','later','within')})


def archive(arm):
    folder=ROOT/'runs'/('fit'+arm)
    with contextlib.redirect_stdout(io.StringIO()):
        raw,scores=quiet.verify(arm)
    env=json.loads((folder/'env.json').read_text())
    source=json.loads((folder/'sha.json').read_text())
    app=Path(json.loads((folder/'invocation.json').read_text())['app'])
    for f in ['gateway/session_orchestrator.py','gateway/clause_splitter.py','workers/qwen3_tts_server.py','web/index.html']:
        need(source[str(app/f)]==sha((ROOT/'apps'/env['APP_VARIANT']/f).read_bytes()),'app digest')
    session=replay_methods(env)
    rows=[]
    for n,(v,m) in enumerate(zip(raw,scores),1):
        need(not (v['early'] or v['barge'] or v['metrics'].get('spec_discard')), 'ambiguous worker attribution')
        need(all(math.isfinite(t) for t,_ in v['events']), 'invalid event time')
        row=prior.inspect(folder,v,n,{})
        row.pop('readback')  # No readback search in this tool.
        need(row['timing'] and row['pcm_sha256']==m['pcm_sha256'],'PCM verification')
        need(abs(row['timing']['underrun_ms']-m['web_underrun_ms'])<.01,'underrun disagreement')
        row.update({k:m[k] for k in ('speech_to_sustained_ms','web_sustained_ms','web_max_stall_ms','web_quiet_ms','web_end_ms')})
        row['packet_sizes']=[p[2] for p in v['timeline']]
        candidates(session,v,row['clauses'])
        rows.append(row)
    reconcile(folder,rows,arm)
    files=[folder/n for n in ('voice.jsonl','gw.log','tts.log','env.json','sha.json','invocation.json')]
    files.extend(folder/(r['tag']+'.wav') for r in rows)
    for row in rows: row['summary']=totals([row])
    return dict(arm=arm,inputs={f.name:sha(f.read_bytes()) for f in files},summary=totals(rows),rows=rows)


def compare(a,b):
    need([r['id'] for r in a['rows']]==[r['id'] for r in b['rows']]==quiet.ids,'pair order')
    out=[]
    for x,y in zip(a['rows'],b['rows']):
        need(x['input_sha256']==y['input_sha256'],'different input')
        p=dict(id=x['id'],same_asr=x['asr']==y['asr'],same_reply=x['reply']==y['reply'],
               same_pcm=x['pcm_sha256']==y['pcm_sha256'],same_packets=x['packet_sizes']==y['packet_sizes'])
        left,right=x['clauses'],y['clauses']
        p['same_clauses']=[c['text'] for c in left]==[c['text'] for c in right]
        p['same_attempts']=[c['options'][:c['attempts']] for c in left]==[c['options'][:c['attempts']] for c in right]
        p['clean']=not any(c['failed'] or c['tail_cut'] for c in left+right)
        p['strict']=all(v for k,v in p.items() if k!='id')
        p['delta_ms']={k:y['summary'][k]-x['summary'][k] for k in ('first_ms','later_ms','within_ms','total_ms','retry_worker_ms')}
        p['delta_ms'].update({k:y[k]-x[k] for k in ('speech_to_sustained_ms','web_max_stall_ms','web_end_ms')
                              if y[k] is not None and x[k] is not None})
        p['quiet_matches']=[]
        if p['same_clauses'] and p['same_asr'] and p['same_reply']:
            for u,v in zip(left,right):
                if not v['quiet_hit']: continue
                matched=(u['worker'][0]['reason']=='no-onset' and u['options'][0]==v['options'][0])
                p['quiet_matches'].append(dict(order=v['order'],same_pcm=u['pcm_sha256']==v['pcm_sha256'],
                       original_reason=u['worker'][0]['reason'],
                       worker_first_attempt_delta_ms=v['worker'][0]['total_ms']-u['worker'][0]['total_ms'] if matched else None,
                       boundary_delta_ms=v['boundary_ms']-u['boundary_ms'],inside_delta_ms=v['inside_ms']-u['inside_ms']))
        out.append(p)
    return out


def report(arm):
    print(arm['arm'],json.dumps(arm['summary'],ensure_ascii=False))
    for row in arm['rows']:
        s=row['summary']
        print(f"{row['id']} first={s['first_ms']:.2f} later={s['later_ms']:.2f} within={s['within_ms']:.2f} total={s['total_ms']:.2f}")
        for c in row['clauses']:
            if c['attempts']>1 or c['tail_cut'] or c['failed']:
                print(f"  #{c['order']} {c['text']} retry_worker={c['retry_ms']:.2f} boundary={c['boundary_ms']:.2f} inside={c['inside_ms']:.2f}",
                      [(w['line'],w['reason'],w['total_ms']) for w in c['worker']],c['flags'])


def rounded(value):
    if isinstance(value,float): return round(value,4)
    if isinstance(value,list): return [rounded(x) for x in value]
    if isinstance(value,dict): return {k:rounded(v) for k,v in value.items()}
    return value


def save(name,data):
    target=HERE/name
    payload=json.dumps(rounded(data),indent=1,ensure_ascii=False,allow_nan=False)+'\n'
    if target.exists():
        need(target.read_text()==payload,'saved evidence mismatch: '+name)
    else:
        with target.open('x') as f: f.write(payload)


def main():
    if not __debug__: raise RuntimeError('assertions required')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pair',action='store_true')
    args=parser.parse_args()
    os.chdir(ROOT)
    a=archive('F32')
    save('F32.json',a)
    report(rounded(a))
    if args.pair:
        if not (ROOT/'runs/fitF37/voice.jsonl').is_file():
            print('F37 未归档，未做配对，未生成 F37 结果。',file=sys.stderr)
            return 2
        b=archive('F37')
        pairs=compare(a,b)
        save('pair.json',dict(F32_inputs=a['inputs'],F37=b,pairs=pairs))
        report(rounded(b))
        print(json.dumps(rounded(pairs),ensure_ascii=False,indent=1))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
