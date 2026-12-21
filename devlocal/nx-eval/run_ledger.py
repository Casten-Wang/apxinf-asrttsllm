"""Board evidence inventory. A completed process is not a passing quality test."""
import argparse,csv,hashlib,json,re
from pathlib import Path as P
from resources import summarize

def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read_json(p):return json.loads(p.read_text()) if p.is_file() else {}

def describe(name):
    p=P('runs')/name; log=P(name+'.log');text=log.read_text(errors='replace') if log.is_file() else ''
    exits=re.findall(r'\[EXIT\] exit_code=(\d+) ',text); end=exits[-1] if exits else None
    inv=read_json(p/'invocation.json');env=read_json(p/'env.json');sha=read_json(p/'sha.json')
    safety='safety stop' in text
    status=('safety_stop' if safety else 'nonzero' if end and end!='0' else 'exited' if end=='0' else 'unconfirmed')
    record=dict(name=name,arm=inv.get('arm'),parts=inv.get('parts'),result=status,exit_code=end,
        reaped=' reaped [' in text,app=inv.get('app'),commands=inv.get('commands'),
        log_hash=digest(log) if log.exists() else None,errors=[x[:250] for x in text.splitlines() if re.match(r'^\w*Error:',x)])
    record['raw_hashes']={f.name:digest(f) for f in sorted(p.glob('*')) if f.suffix in ('.json','.jsonl','.tsv')}
    for key,path in [('asr','ASR_SO_DIR'),('llm','LLM_BIN'),('tts','TTS_LIB_DIR')]:
        record[key+'_sha256']=sha.get(env.get(path,'')+('' if key=='llm' else '/apxinf_py.so'))
    for key in ('session_orchestrator.py','clause_splitter.py','asr_worker.py','qwen3_tts_server.py','index.html'):
        record[key]=next((v for k,v in sha.items() if '/apps/' in k and k.endswith('/'+key)),None)
    if (p/'memory.tsv').is_file() and len((p/'memory.tsv').read_text().splitlines())>1:
        s=summarize(p)
        for key in ['before_MiB','min_available_MiB','extra_swap_MiB','peak_C']:record[key]=s[key]
        record['startup_s']=s['ready'];record['probe']={k:v for k,v in s['phases'].items() if k.endswith('.py')}
        flags=[]
        if s['min_available_MiB']<=2400:flags.append('memory')
        if s['extra_swap_MiB']>=32:flags.append('swap')
        if s['peak_C']>=84:flags.append('temperature')
        record['reserve_flags']=flags
        power=[r['power'] for r in record['probe'].values() if r['power']]
        sec=sum(r['seconds'] for r in power)
        if sec:
            record['rail_s']=sec;record['board_J']=sum(r['joules'] for r in power)
            record['mean_W']=record['board_J']/sec;record['peak_W']=max(r['peak_sample_W'] for r in power)
    return record

def inventory():
    names={p.name for p in P('runs').iterdir() if p.is_dir() and (p/'memory.tsv').exists()}
    names.update(p.stem for p in P('.').glob('*.log') if '[START]' in p.read_text(errors='replace') or p.stat().st_size==0)
    return [describe(x) for x in sorted(names)]

def save(out):
    rows=inventory();out.mkdir(parents=True,exist_ok=True)
    (out/'runs.json').write_text(json.dumps(rows,indent=2,ensure_ascii=False,allow_nan=False)+'\n')
    with (out/'runs.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in rows for k in r if k not in ('raw_hashes','probe'))));writer.writeheader()
        for r in rows:writer.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v for k,v in r.items() if k in writer.fieldnames})
    print(len(rows),'inventoried')
    for tag in ('nonzero','safety_stop','unconfirmed'):print(tag,[r['name'] for r in rows if r['result']==tag])
    print('completed with small reserve',[(r['name'],r['reserve_flags']) for r in rows if r['result']=='exited' and r.get('reserve_flags')])
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--out',required=True,type=P);save(parser.parse_args().out)
