"""Run a separate nine-speaker row set on admitted configurations only."""
import sys,json,hashlib,subprocess,re
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from meeting10.meeting_probe import cases,digest
import matched

def ensure(arm,fit,label,go):
    rows=cases(); ids=[r['id'] for r in rows];command='meeting10/meeting_probe.py '+' '.join(ids)
    assert all(re.fullmatch('[a-zA-Z0-9_-]+',s) for s in (arm,fit,label))
    matched.admit(arm,fit,['w00_weather','w03_fruits','n02_short_command'])
    sig=matched.identity(P('runs',fit),arm);run=P('runs',label)
    if not run.exists():
        print(label,command,flush=True)
        if not go:return
        subprocess.run(['./bench.sh',arm,label,'all',command],check=True)
    inv=json.loads((run/'invocation.json').read_text()); assert (inv['arm'],inv['parts'],inv['commands'])==(arm,'all',[command])
    sha=json.loads((run/'sha.json').read_text());assert sha[str(P(inv['app']).parents[1]/'meeting10/meeting_probe.py')]==digest(P('meeting10/meeting_probe.py').read_bytes())
    assert matched.identity(run,arm)==sig
    s=matched.summarize(run);assert s['exit_ok'] and not s['safety_stop'] and s['peak_C']<84 and s['min_available_MiB']>2400 and s['extra_swap_MiB']<32
    assert "reaped ['llm', 'tts', 'asr', 'gw', 'probe']" in P(label+'.log').read_text()
    assert rows==json.loads((run/'meeting.json').read_text())
    starts=list(map(json.loads,(run/'starts.jsonl').read_text().splitlines()));assert len(starts)==9 and max(x['temp_mC'] for x in starts)<=75800
    raw=list(map(json.loads,(run/'voice.jsonl').read_text().splitlines()));assert len(raw)==9
    for row,expect in zip(raw,rows):assert all(row[k]==v for k,v in expect.items()) and row['eos'] is False
    print('verified',label,len(raw),'observed',s['min_available_MiB'],s['peak_C'])

if __name__=='__main__':
    assert __debug__ and len(sys.argv) in (4,5) and sys.argv[4:] in ([],['--execute'])
    catalog=json.loads(P('catalog.json').read_text())+cases()
    P('reports/evidence/meeting10.json').write_text(json.dumps(catalog,ensure_ascii=False,indent=1))
    ensure(*sys.argv[1:4],bool(sys.argv[4:]))
