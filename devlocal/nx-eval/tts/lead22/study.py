"""Replay isolated clause records. No waveform editing, device access or model calls."""
import argparse, json, statistics, sys
from pathlib import Path as P
import numpy as np
HERE=P(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'clauses_audit'))
from audit import scheduled, validate

def inspect(x):
    # First 4 active 5 ms windows within 50 ms, on *emitted* PCM only.
    block=x[:len(x)//120*120].reshape(-1,120).astype('float32')
    levels=np.sqrt(np.mean((block/32768)**2,axis=1))
    hit=np.flatnonzero(levels>.01).tolist()
    j=next((a for a,b in zip(hit,hit[3:]) if b-a<10),None)
    if j is None:return {'active_ms':None}
    # A hypothetical 30 ms preroll after the isolated pulse would discard these samples.
    part=block[:max(0,j-6)]
    weak=(levels[:len(part)]>.001)&(levels[:len(part)]<=.01)
    quiet=0;best=0
    for frame in part:
        quiet=quiet+5 if np.max(np.abs(frame))<=16 else 0
        best=max(quiet,best)
    return dict(active_ms=j*5,discard_ms=len(part)*5,weak_ms=int(weak.sum()*5),
                longest_quiet_ms=best,peak=int(np.max(np.abs(part))) if len(part) else 0)

def buffered(r,target=None):
    # Hold until 150 ms of PCM or EOS. Optional timer releases the first buffer
    # early if it is long enough to cover the expected next arrival at target.
    at=r['arrivals_ms'];sz=r['packet_samples']
    if not sz:return r
    release=at[0];count=0
    for i,n in enumerate(sz):
        count+=n
        if count>=3600:
            release=at[i];break
    else:release=r['total_ms']
    if target is not None and sz[0]<3600:
        release=min(release,at[0]+max(0,target-20-sz[0]/24))
    return {**r,'arrivals_ms':[max(t,release) for t in at]}

def run(d):
    rows=[]
    for r in json.loads((d/'results.json').read_text())['rows']:
        x,_=validate(d/'pcm'/f"{r['key']}_{r['round']}.pcm",r)
        row=dict(key=r['key'],sha=r['sha256'],**inspect(x))
        for name,target in [('fixed',None),('timer',200),('none',0)]:
            rec=buffered(r,target); assert rec['packet_samples']==r['packet_samples']
            m=scheduled(x,rec,20)
            row[name]=[m[k] for k in ('sustained_ms','underrun_ms','max_stall_ms')]
        rows.append(row)
    return rows

def report(data):
    text=['# 首字和首包缓冲离线复算','','按单句原始 PCM、长度、到包时间和探针指标逐一验证。对照中不删音频。5 ms 窗满幅 RMS 超过 1%，50 ms 里至少 4 窗的第一窗作为候选起点。只检查网关已经输出的波形，不能重建此前已丢弃的原始样本。','',
    '|批次|样本|候选起点 ≥100 ms|这部分中保留 30 ms 仍会丢低音量段 ≥20 ms|这部分中有连续 60 ms 每样本绝对值 ≤16|','|---|---:|---:|---:|---:|']
    for name,rows in data.items():
        late=[r for r in rows if (r['active_ms'] or 0)>=100]
        text.append(f"|{name}|{len(rows)}|{len(late)}|{sum(r['weak_ms']>=20 for r in late)}|{sum(r['longest_quiet_ms']>=60 for r in late)}|")
    text+=['','低音量为 0.1% 到 1% RMS 的累计时长，可能含辅音、气声或噪声。不能当作静音直接抹去。','', '## 改变起播时机','','把每句当成第一句。fixed 等攒够 150 ms 或结束。timer 在此基础上最迟等到首包到达后 max(0, 200 − 20 − 首包音频时长) ms。none 立即转发。网页起播与重新排播均加 20 ms。计算 10 ms 窗的持续出声，使用相对 fixed 的逐句差。只模拟单句，未计异步定时误差、多句重试、上游、网络和硬件。','',
    '|批次|方案|可比|持续首声中位 ms|提前 >1 ms 条数|平均提前 ms|新增断流条数|累计断流增加 >1 ms 条数|最长单次断流 ms|','|---|---|---:|---:|---:|---:|---:|---:|---:|']
    for name,rows in data.items():
        for mode in ['fixed','timer','none']:
            pairs=[(r['fixed'],r[mode]) for r in rows if r['fixed'][0] is not None and r[mode][0] is not None]
            if not pairs:continue
            gains=[a[0]-b[0] for a,b in pairs]
            text.append(f'|{name}|{mode}|{len(pairs)}|{statistics.median(b[0] for a,b in pairs):.1f}|{sum(g>1 for g in gains)}|{statistics.mean(gains):.1f}|{sum(a[1]==0 and b[1]>0 for a,b in pairs)}|{sum(b[1]-a[1]>1 for a,b in pairs)}|{max(b[2] for a,b in pairs):.1f}|')
    return '\n'.join(text)+'\n'

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('runs',nargs='+',type=P);p.add_argument('--out',required=True,type=P);a=p.parse_args()
    data={d.name:run(d) for d in a.runs};assert len(data)==len(a.runs)
    result=report(data);a.out.mkdir(exist_ok=False,parents=True)
    (a.out/'rows.json').write_text(json.dumps(data,ensure_ascii=False,indent=1,allow_nan=False));(a.out/'report.md').write_text(result);print(result)
