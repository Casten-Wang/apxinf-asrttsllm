"""Freeze an offline evidence index. Never equate a successful command with valid speech."""
import csv,json,hashlib,statistics,math,sys,re
from pathlib import Path as P
from resources import summarize

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def load(p):return json.loads(p.read_bytes())
def rows(p):return list(map(json.loads,p.read_text().splitlines()))
def identity(p):
    cfg=load(p/'env.json'); hashes=load(p/'sha.json'); entry={}
    for var,suffix in [('ASR_SO_DIR','/apxinf_py.so'),('TTS_LIB_DIR','/apxinf_py.so'),('LLM_BIN','')]:
        path=cfg[var]+suffix;entry[var]=hashes.get(path)
    for name in ('session_orchestrator.py','asr_worker.py','qwen3_tts_server.py','voice.py','catalog.json','index.html'):
        found=[v for k,v in hashes.items() if k.endswith('/'+name)]
        assert len(set(found))<=1,(p,name);entry[name]=found[0] if found else None
    return entry

def index():
    result=[]
    for p in sorted(P('runs').glob('*/memory.tsv')):
        run=p.parent;log=P(run.name+'.log')
        if not log.exists():continue
        text=log.read_text(errors='replace'); inv=run/'invocation.json'; m=summarize(run)
        m['identity']=identity(run); m['invocation']=load(inv) if inv.exists() else None
        m['teardown']=re.findall(r'min MiB \d+ reaped (.+)',text)
        m['outcome']='safety' if m['safety_stop'] else 'ok' if m['exit_ok'] else 'error' if '[EXIT]' in text else 'unknown'
        m['exceptions']=[t[:500] for t in text.splitlines() if re.match('^(RuntimeError|AssertionError|ValueError|TimeoutError|FileNotFoundError):',t)]
        m['data']={f.name:sha(f) for f in sorted(run.iterdir()) if f.suffix in ('.json','.jsonl','.tsv','.log')}
        m['voice_rows']=len(rows(run/'voice.jsonl')) if (run/'voice.jsonl').exists() else None
        result.append(m)
    return result

def paired():
    a,b=[P('runs/refB-'+part) for part in ('common','controls')];assert identity(a)==identity(b)
    def env(p):return {k:v for k,v in load(p/'env.json').items() if k not in ('RUN_DIR','LLM_PID_FILE')}
    assert env(a)==env(b)
    def batch(p,report):
        raw=p/'voice.jsonl'; rr=rows(raw);table={}
        with P('reports',report,'rows.csv').open(encoding='utf-8-sig') as f:
            for r in csv.DictReader(f):
                assert r['source_voice_sha256']==sha(raw) and r['id'] not in table
                t=rr[int(r['source_line'])-1]; assert t['id']==r['id'] and t['sha256']==r['sha256']
                table[r['id']]=(t,r)
        assert len(table)==len(rr);return table
    auto=batch(a,'auto25');control=batch(b,'bcontrol');assert len(auto)==25 and len(control)==8
    matched=[]
    for key,(t,c) in control.items():
        orig,r=auto[key];assert not orig['eos'] and t['eos'] and t['eos_accepted'] and json.loads(c['triggers'])==['explicit_eos']
        assert all(r[k]==c[k] for k in ['id','sha256','ref','history_sha256']) and r['performance']==c['performance']=='True'
        row=dict(id=key,sha256=c['sha256'],automatic=json.loads(r['triggers']),same_asr=r['asr']==c['asr'],same_reply=r['reply']==c['reply'],same_pcm=r['pcm_sha256']==c['pcm_sha256'])
        for k in ('ttfa_ms','pcm_ms','web_voice_ms','web_sustained_ms','speech_to_web_ms','web_underrun_ms'):
            x,y=float(r[k]),float(c[k]);row[k]=[x,y,round(y-x,3)]
        matched.append(row)
    stats={}
    for k in matched[0]:
        if not k.endswith('_ms'):continue
        stats[k]=[dict(p50=round(statistics.median(v),3),p95=sorted(v)[math.ceil(.95*len(v))-1]) for v in zip(*(r[k] for r in matched))]
    return dict(order=['auto','explicit','explicit_minus_auto'],stats=stats,items=matched)

def main(name):
    root=P('reports',name); assert not root.exists();data=index();pairs=paired();weights=load(P('runs/modelIDs/weights.json'))
    assert len(weights)==len(set(x['path'] for x in weights))==55 and sum(x['bytes'] for x in weights)==8099711444
    root.mkdir(); (root/'index.json').write_text(json.dumps(dict(model_manifest=sha(P('runs/modelIDs/weights.json')),runs=data),indent=2,allow_nan=False))
    (root/'endpoint.json').write_text(json.dumps(pairs,indent=2,ensure_ascii=False,allow_nan=False))
    with (root/'batches.csv').open('w',encoding='utf-8-sig') as f:
        writer=csv.writer(f);writer.writerow(['批次','进程退出情况','回收记录','语音行数','最低可用 MiB','新增交换 MiB','峰温 °C','异常'])
        for m in data:writer.writerow([m['label'],m['outcome'],bool(m['teardown']),m['voice_rows'],round(m['min_available_MiB'],2),m['extra_swap_MiB'],m['peak_C'],' '.join(m['exceptions'])])
    print(len(data),[(m['label'],m['outcome']) for m in data if m['outcome']!='ok']);print(pairs['stats']);print({k:sum(r[k] for r in pairs['items']) for k in ['same_asr','same_reply','same_pcm']})
if __name__=='__main__':main(sys.argv[1])
