"""Recover server-only timings after the last recorded health check in the A backup."""
import re,hashlib,json,statistics,math
from pathlib import Path
ROOT=Path('reports/evidence/a-backup10')

def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def extract(root=ROOT):
    for line in (root/'hashes.sha256').read_text().splitlines():
        want,name=line.split(); assert digest(root/name)==want
    gateway=(root/'gateway.log').read_text().splitlines()
    split=max(i for i,line in enumerate(gateway,1) if 'GET /health ' in line)
    tail=gateway[split:]; n=sum('connection open' in l for l in tail)
    assert n>0 and n==sum('trigger=vad_hangover' in l for l in tail)==sum('asr spec=True' in l and 'used=True' in l for l in tail)
    rows=[]
    for i,line in enumerate(gateway,1):
        if '[gw] ttfa=' not in line:continue
        numbers={k:float(v) for k,v in re.findall(r'([a-z_]+)=([0-9.]+)',line)}
        assert set(numbers)==set('ttfa asr_wait asr_ms llm_ttft first_clause_ready tts_first'.split())
        rows.append(dict(line=i,**numbers))
    final=[r for r in rows if r['line']>split];assert len(final)==n
    tts=(root/'q3tts.log').read_text().splitlines()
    starts=[i for i,l in enumerate(tts) if l.startswith('[q3tts] text=') and "text='我无法获取'" in l]
    assert len(starts)>=n
    groups=[tts[a:b] for a,b in zip(starts[-n:],starts[-n+1:]+[len(tts)])]
    assert all(len(g)==3 and all(l.endswith('complete=True') for l in g) for g in groups)
    def metrics(data):
        def stat(k):
            vs=sorted(r[k] for r in data)
            return dict(p50=round(statistics.median(vs),3),mean=round(statistics.mean(vs),3),p95=vs[math.ceil(len(vs)*.95)-1])
        return dict(n=len(data),**{k:stat(k) for k in data[0] if k!='line'})
    return dict(archive_only=True,paired_input_verified=False,client_pcm_time_available=False,last_health_line=split,final_gateway=metrics(final),all_gateway=metrics(rows),gateway_rows=rows,tts_suffix=dict(first_line=starts[-n]+1,groups=n,complete=sum(map(len,groups)),correlation_id_available=False))

if __name__=='__main__':
    value=extract();print(value['final_gateway']); print(value['all_gateway']['ttfa'])
    (ROOT/'recomputed.json').write_text(json.dumps(value,indent=2)+'\n')
