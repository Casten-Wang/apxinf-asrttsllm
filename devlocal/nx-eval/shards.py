"""Split only independent conversations. Keep each multi-turn trace on its own socket."""
import argparse,ast,json,hashlib,subprocess,shutil
from pathlib import Path as P
from resources import summarize

def plan(part):
    catalog=json.loads(P('catalog.json').read_text())
    def ids(group):return [r['id'] for r in catalog if r['group']==group]
    if part=='turns':return [ids(g) for g in ('s1','s2')]
    if part=='common':
        seq=ids('base');return [seq[:5],seq[5:8],seq[8:12],seq[12:16],seq[16:22],seq[22:]]
    # Read the fixed voice.py mix definition without importing the board client.
    node,=[n for n in ast.walk(ast.parse(P('voice.py').read_text())) if isinstance(n,ast.List) and len(n.elts)==12 and isinstance(n.elts[0],ast.Constant) and n.elts[0].value=='noise_white_s10_w00']
    mix=ast.literal_eval(node);assert set(mix)<=set(ids('degraded'))
    if part=='hard':
        pool=[r for r in catalog if r['group']=='holdout']; speakers=list(dict.fromkeys(r['speaker'] for r in pool))
        first={next(x['id'].split('_')[0] for x in pool if x['speaker']==sp) for sp in speakers}
        seq=mix+[r['id'] for r in pool if r['id'].split('_')[0] in first and r['condition'] in ('clean','lp800','noise0','mixed')];assert len(set(seq))==44
    elif part=='extra':seq=[i for i in ids('degraded') if i not in mix];assert len(seq)==87
    else:raise ValueError(part)
    return [seq[i:i+6] for i in range(0,len(seq),6)]

def execute(arm,prefix,part,go):
    paths=[];rows=[];runs=[];ref=None
    for i,ids in enumerate(plan(part),1):
        label=f'{prefix}-{part}-{i:02d}';run=P('runs')/label;cmd='voice.py '+' '.join(ids)
        if not go:print(label,cmd);continue
        if not run.exists():
            if P(label+'.log').exists():raise ValueError('check existing log '+label)
            subprocess.run(['./bench.sh',arm,label,'all',cmd],check=True)
        stats=summarize(run);inv=json.loads((run/'invocation.json').read_text())
        assert inv['arm']==arm and inv['commands']==[cmd] and stats['exit_ok'] and not stats['safety_stop'],label
        sha=json.loads((run/'sha.json').read_text());cfg=json.loads((run/'env.json').read_text())
        for k in ('LLM_PID_FILE','RUN_DIR'):cfg.pop(k)
        signature=(cfg,{k:v for k,v in sha.items() if '/apps/' in k or k==str(P(inv['app']).parents[1]/'voice.py') or k.endswith(('apxinf_py.so','catalog.json','apxinf-llm-server','apxinf-llm-server-r2f'))})
        if ref is None:ref=signature
        assert ref==signature,'changed code/configuration'
        batch=list(map(json.loads,(run/'voice.jsonl').read_text().splitlines()));assert ids==[r['id'] for r in batch]
        for r in batch:
            r['shard']=label;rows.append(r);wav=run/(r['tag']+'.wav')
            if r.get('timeline'):assert wav.exists();paths.append(wav)
        runs.append(dict(label=label,voice_sha256=hashlib.sha256((run/'voice.jsonl').read_bytes()).hexdigest()))
        if stats['peak_C']>=84.5 or stats['extra_swap_MiB']>=32 or stats['min_available_MiB']<2300:raise ValueError('review before continuing '+label)
    if not go:return
    out=P('reports/shards')/(prefix+'-'+part);out.mkdir(parents=True,exist_ok=False)
    for path in paths:(out/path.name).symlink_to(path.resolve())
    (out/'sources.json').write_text(json.dumps(runs,indent=2));(out/'voice.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows))
    print(out,len(rows),flush=True)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('arm');p.add_argument('prefix');p.add_argument('parts',nargs='+');p.add_argument('--execute',action='store_true');a=p.parse_args()
    for part in a.parts:execute(a.arm,a.prefix,part,a.execute)
