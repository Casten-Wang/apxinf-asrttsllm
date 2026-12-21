"""Fixed development contrasts. Literal and spoken variants share the intended number."""
from pathlib import Path
import os,json
from tts_probe import request,measure
CASES=[('temp','-5度，出门记得保暖。','零下五度，出门记得保暖。'),('cost','3.14元。','三点一四元。'),('speed','请调到1.25倍速。','请调到一点二五倍速。'),('date','请在9:35出发。','请在九点三十五分出发。'),('delta','温差是-3.5度。','温差是负三点五度。'),('pct','电量剩下37%。','电量剩下百分之三十七。'),('code','验证码是0531。','验证码是零五三一。'),('train','请乘坐G102次列车。','请乘坐G一零二次列车。'),('money','一共是1,250.50元。','一共是一千二百五十点五零元。'),('ratio','今天的比分是2:1。','今天的比分是二比一。')]
def plan():
    return {name+'_'+suffix:(text,spoken) for name,raw,spoken in CASES for suffix,text in [('literal',raw),('spoken',spoken)]}
if __name__=='__main__':
    p=Path(os.environ['RUN_DIR']);(p/'pcm').mkdir();cases=plan();assert len(cases)==20
    (p/'references.json').write_text(json.dumps({k:s for k,(_,s) in cases.items()},ensure_ascii=False))
    results=dict(texts={k:t for k,(t,_) in cases.items()},rounds=1,rows=[],issues=[])
    for k,(text,spoken) in cases.items():
        try:
            packets,arrival,total=request(18404,text);r=measure(packets,arrival,total)
            (p/'pcm'/(k+'_0.pcm')).write_bytes(b''.join(packets));results['rows'].append(dict(key=k,round=0,**r))
            if r['active_ms']<100 or (r['lead_ms'] or 0)>=900 or r['clip_fraction']>.001:results['issues'].append([k,'audio'])
            print(k,r['active_ms'],r['lead_ms'],r['total_ms'],flush=True)
        except (ValueError,OSError,EOFError) as e: results['issues'].append([k,repr(e)])
        (p/'results.json').write_text(json.dumps(results,ensure_ascii=False,allow_nan=False))
    if len(results['rows'])!=len(cases):raise SystemExit(2)
