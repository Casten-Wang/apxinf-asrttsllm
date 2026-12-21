"""Run a warm block with the unmodified client and per-turn safety checks."""
import argparse,hashlib,json,re,subprocess,sys
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from matched import identity,admit,validate_rows,summarize
from voice_report import selections,REPS

def verify(arm,prefix,fit,part,go):
    assert __debug__ and all(re.fullmatch('[a-zA-Z0-9_-]+',s) for s in (arm,prefix,fit))
    catalog={r['id']:r for r in json.loads(P('catalog.json').read_text())}
    plans,_=selections(catalog)
    ids=plans[part]; label=prefix+'-'+part; folder=P('runs',label)
    command='paced14/voice.py '+' '.join(ids)
    print(arm,label,len(ids),flush=True)
    if not folder.exists() and not go:return
    admit(arm,fit,['w00_weather','w03_fruits','n02_short_command']);sig=identity(P('runs',fit),arm)
    if not folder.exists():
        assert not P(label+'.log').exists()
        subprocess.run(['./bench.sh',arm,label,'all',command],check=True)
    assert identity(folder,arm)==sig
    meta=json.loads((folder/'invocation.json').read_text()); assert (meta['arm'],meta['parts'],meta['commands'])==(arm,'all',[command])
    sha=json.loads((folder/'sha.json').read_text())
    for f in ['paced14/voice.py','meeting10/meeting_probe.py']:
        assert sha[str(P(meta['app']).parents[1]/f)]==hashlib.sha256(P(f).read_bytes()).hexdigest()
    s=summarize(folder)
    assert s['exit_ok'] and not s['safety_stop'] and s['peak_C']<84 and s['min_available_MiB']>2400 and s['extra_swap_MiB']<32,s
    assert "reaped ['llm', 'tts', 'asr', 'gw', 'probe']" in P(label+'.log').read_text()
    def lines(f):return list(map(json.loads,(folder/f).read_text().splitlines()))
    rows=lines('voice.jsonl');steps=lines('starts.jsonl')
    assert len(ids)==len(steps)==validate_rows('voice.py '+' '.join(ids),rows,catalog)
    for r,t in zip(rows,steps):
        assert all(r[k]==t[k] for k in ('tag','id','eos')) and 10000<t['temp_mC']<=75800 and t['avail_kib']>2400*1024
    print('verified',label,len(ids),'cooling_s',sum(t['wait_s'] for t in steps),'min MiB',s['min_available_MiB'],'C',s['peak_C'],flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--arm',action='append',required=True);p.add_argument('parts',nargs='+',choices=['common','turns','barge','hard','controls','extra']+REPS);p.add_argument('--execute',action='store_true');a=p.parse_args()
    for n,part in enumerate(a.parts):
        for arm in (a.arm[::-1] if n%2 else a.arm):verify(*arm.split(':'),part,a.execute)
