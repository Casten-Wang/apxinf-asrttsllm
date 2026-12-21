"""Recreate websocket playout, starting at the last input packet. No mic/speaker delay."""
import argparse,json,wave,hashlib,math,re
from pathlib import Path as P
from playout import schedule,calculate
from listening14 import collect,sha

def render(timeline,pcm):
    if not timeline or len(set(x[1] for x in timeline))!=1:raise ValueError('need one epoch')
    if not all(math.isfinite(t) and -180000<t<180000 and type(n)==int and n>0 and n%2==0 for t,_,n in timeline):raise ValueError('bad packet')
    if len(pcm)!=sum(x[2] for x in timeline) or any(a[0]>b[0] for a,b in zip(timeline,timeline[1:])):raise ValueError('size or time mismatch')
    spans,gaps,end=schedule(timeline)
    origin=min(0,round(spans[0][2]*24));result=bytearray();pos=origin
    for a,b,t in spans:
        start=round(t*24)
        if start<pos-1:raise ValueError('nonmonotone schedule')
        # Round the absolute presentation timestamp to avoid accumulated sample drift.
        result.extend(bytes(2*max(start-pos,0)));result.extend(pcm[2*a:2*b]);pos=max(pos,start)+b-a
    assert abs(pos/24-end)<=1.01/24
    return bytes(result),origin,gaps

def make(table,out,reads):
    rows,_=collect(table,reads);out.mkdir(parents=True,exist_ok=False);index=[]
    md=['# 排播复听对照','','按客户端最后一帧输入对齐，网页首次调度和断流后恢复各加 20 ms。重建版将首响前的等待和到包断流写成静音。原版只串联收到的 PCM。两者均不含声卡、扬声器和麦克风。首包提前到达时保留提前的部分，起点偏移另存。','', '按最长活动段断流排序，仅列有持续起音、输入身份和事件完整的单轮记录。故障、截尾与读错仍可能存在。单位为毫秒。','', '| 版本 | 样本 | 持续首响 | 最长断流 | 累计断流 | 含等待 | 连续音轨 | 分句失败 |', '|---|---|---:|---:|---:|---|---|---|']
    for row in sorted((r for r in rows if r['observed']),key=lambda r:-r['web_max_stall_ms']):
        src=P('runs')/row['source'];v=json.loads((src/'voice.jsonl').read_text().splitlines()[row['line']-1]);assert v['id']==row['id']
        calc=calculate(src,v)
        for k in ('web_sustained_ms','web_underrun_ms','web_max_stall_ms'):assert abs(calc[k]-row[k])<.02
        source=src/(v['tag']+'.wav');assert source.resolve().as_uri()==row['audio']
        with wave.open(str(source),'rb') as f:pcm=f.readframes(f.getnframes())
        assert sha(pcm)==row['pcm_sha256']==calc['pcm_sha256']
        audio,origin,gaps=render(v['timeline'],pcm)
        dest=out/f"{src.name}-{row['line']:03d}.wav";assert not dest.exists()
        with wave.open(str(dest),'wb') as f:f.setparams((1,2,24000,0,'NONE','not compressed'));f.writeframes(audio)
        with wave.open(str(dest),'rb') as f:assert audio==f.readframes(f.getnframes())
        u=dest.resolve().as_uri();index.append(dict(row,render=u,render_sha256=sha(dest.read_bytes()),origin_ms=origin/24,gaps_samples_ms=gaps))
        md.append(f"| {row['arm']} | {row['id']} | {row['web_sustained_ms']:.0f} | {row['web_max_stall_ms']:.0f} | {row['web_underrun_ms']:.0f} | [重建]({u}) | [原音]({row['audio']}) | {row['fault']} |")
    (out/'replay.md').write_text('\n'.join(md)+'\n');(out/'replay.json').write_text(json.dumps(index,ensure_ascii=False,indent=1,allow_nan=False));print(out,len(index),'of',len(rows))
if __name__=='__main__':
    assert __debug__;p=argparse.ArgumentParser();p.add_argument('table',type=P);p.add_argument('out',type=P);p.add_argument('--read',nargs='*',type=P,default=[]);a=p.parse_args();make(a.table,a.out,a.read)
