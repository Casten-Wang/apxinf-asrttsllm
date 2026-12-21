"""Summarize last acceptance vs nominal duration and cached ASR PCM horizon."""
import json, math
from replay import HERE, BASE, accepted, sha
from make_patch_v2 import diff

ARMS=('base','v1','v2')
KEYS=('endpoint','content','window')

def readrows():return list(map(json.loads,(HERE/'results_v2.jsonl').read_text().splitlines()))

def rank(samples):
    if not samples:return None
    return sorted(samples)[math.ceil(.95*len(samples))-1]


def metrics(r,a):
    ends=[e for e in r[a]['ends'] if e['accepted']]
    t=r['ms']; active=r['active_ms']
    endpoint=any(e['ms']>=t-200 for e in ends)
    content=any(e['content_ms']>=t-200 and e['start']<=t-200 for e in ends)
    window=active is not None and any(e['content_ms']>=active and e['start']<=active-200 for e in ends)
    return dict(single=len(ends)==1 and endpoint and ends[0]['ms']<=t+1600 and not r[a]['pending'],
                multi=len(ends)>1,none=not ends,endpoint=endpoint,content=content,window=window,
                delay=ends[-1]['ms']-t if endpoint else None)


def summary(rows):
    out={'n':len(rows),'voice':sum(r['ref'] is not None for r in rows)}
    parts=[(r,{a:metrics(r,a) for a in ARMS}) for r in rows]
    voice=[(r,m) for r,m in parts if r['ref'] is not None]
    out['active_reference']=sum(r['active_ms'] is not None for r,m in voice)
    for a in ARMS:
        d={k:sum(m[a][k] for r,m in parts) for k in ('single','multi','none')}
        d.update({k:sum(m[a][k] for r,m in voice) for k in KEYS})
        d['voice_single']=sum(m[a]['single'] for r,m in voice)
        d['no_active_reference']=[r['id'] for r,m in voice if r['active_ms'] is None]
        delays=[m[a]['delay'] for r,m in voice if m[a]['endpoint']]
        d.update(p95=rank(delays),max=max(delays,default=None),
                 first_only_p95=rank([m[a]['delay'] for r,m in voice if m[a]['single']]),
                 control_accepted=[r['id'] for r,m in parts if r['ref'] is None and not m[a]['none']],
                 uncovered={k:[r['id'] for r,m in voice if not m[a][k] and (k!='window' or r['active_ms'] is not None)] for k in KEYS})
        out[a]=d
    for a,b in (('base','v1'),('base','v2'),('v1','v2')):
        pairs=[m[b]['delay']-m[a]['delay'] for r,m in voice if m[a]['endpoint'] and m[b]['endpoint']]
        out[a+'_'+b]=dict(n=len(pairs),p95=rank(pairs),max=max(pairs,default=None),
            changed=[r['id'] for r,m in parts if accepted(r[a])!=accepted(r[b])],
            new_multi=[r['id'] for r,m in voice if m[b]['multi'] and not m[a]['multi']],
            lost={k:[r['id'] for r,m in voice if m[a][k] and not m[b][k]] for k in KEYS},
            recovered={k:[r['id'] for r,m in voice if not m[a][k] and m[b][k]] for k in KEYS})
    return out


def main():
    rows=readrows()
    groups={g:summary([r for r in rows if r['tier']=='neutral' and r['group']==g]) for g in dict.fromkeys(r['group'] for r in rows)}
    tiers={tier:summary([r for r in rows if r['tier']==tier]) for tier in ('neutral','request','question','open')}
    out=dict(source_sha=sha(BASE.encode()),old_patch_sha=sha((HERE/'continuation.patch').read_bytes()),
             patch_sha=sha(diff().encode()),results_sha=sha((HERE/'results_v2.jsonl').read_bytes()),
             n=len(rows),groups=groups,tiers=tiers)
    print('group rows voice, single, multi, endpoint, content, window, p95, paired p95 and max, changed')
    for g,d in list(groups.items())+list(tiers.items()):
        p=d['base_v2']
        print(g,d['n'],d['voice'],*['/'.join(str(d[a][k]) for a in ARMS) for k in ('single','multi','endpoint','content','window','p95')],p['p95'],p['max'],len(p['changed']))
        for k in ('base_v1','base_v2','v1_v2'):
            if d[k]['new_multi'] or any(d[k]['lost'].values()): print(k,'new multi',d[k]['new_multi'],'lost',d[k]['lost'])
    (HERE/'summary_v2.json').write_text(json.dumps(out,indent=2,ensure_ascii=False)+'\n')

if __name__=='__main__':main()
