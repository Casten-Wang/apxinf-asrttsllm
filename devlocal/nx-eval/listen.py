"""Reconstruct the response as scheduled, including time to onset and network underruns."""
import argparse, json, hashlib, wave, csv
from pathlib import Path
import numpy as np
from playout import calculate,schedule

def render(run,r,out):
    metrics=calculate(run,r)
    spans,_,end=schedule(r['timeline'])
    if spans[0][2]<0:raise ValueError('reply begins inside input')
    with wave.open(str(run/(r['tag']+'.wav')),'rb') as w:pcm=np.frombuffer(w.readframes(w.getnframes()),'<i2')
    first=np.rint([t*24 for _,_,t in spans]).astype(int)
    samples=np.zeros(first[-1]+spans[-1][1]-spans[-1][0],'<i2');last=0
    for (a,b,_),p in zip(spans,first):
        assert p>=last
        last=p+b-a;samples[p:last]=pcm[a:b]
    assert abs(len(samples)/24-end)<0.022
    assert np.array_equal(pcm,np.concatenate([samples[p:p+b-a] for (a,b,_),p in zip(spans,first)]))
    name=run.name+'_'+r['id']+'.wav';target=out/name
    with wave.open(str(target),'wb') as w:
        w.setparams((1,2,24000,0,'NONE','not compressed'));w.writeframes(samples.tobytes())
    return dict(run=run.name,id=r['id'],file=name,input_sha256=r['sha256'],question=r['ref'],asr='|'.join(r['asr']),reply=r['reply'],
        source_pcm=metrics['pcm_sha256'],output_sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
        **{k:metrics[k] for k in ('web_voice_ms','web_sustained_ms','web_underrun_ms','web_max_stall_ms','web_quiet_ms')})

def main():
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);p.add_argument('--ids',required=True);p.add_argument('runs',type=Path,nargs='+');a=p.parse_args();a.out.mkdir(parents=True,exist_ok=False)
    keys=a.ids.split(',');rows=[];inputs={};missing=[]
    for run in a.runs:
        selected=set()
        for r in map(json.loads,(run/'voice.jsonl').read_text().splitlines()):
            k=r['id']
            if k not in keys:continue
            assert k not in selected;selected.add(k)
            assert inputs.setdefault(k,r['sha256'])==r['sha256']
            if r['group']=='interrupt' or r.get('multi_epoch') or r.get('early') or r.get('voice_ms') is None or r['error'] or r['replies']!=1 or len(r['asr'])!=1 or r['timeline'][0][0]<0:
                missing.append([run.name,k,'无法重建单轮']);continue
            rows.append(render(run,r,a.out))
        missing.extend([run.name,k,'未采集'] for k in keys if k not in selected)
    with (a.out/'index.csv').open('x',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=rows[0].keys());writer.writeheader();writer.writerows(rows)
    (a.out/'missing.json').write_text(json.dumps(missing,ensure_ascii=False,indent=2))
    lines=['# 同题播放复核','','从输入文件结束起计时。开头保留等待，包间保留按网页调度推算的断流。未加淡化、变速和响度处理。无实体扬声器和麦克风回环。下表只供定位试听，不能据此推断整套成功率。','','| 样本 | 版本 | 首响 ms | 累计断流 ms | 最长断流 ms | 试听 |','|---|---|---:|---:|---:|---|']
    for r in sorted(rows,key=lambda r:keys.index(r['id'])):
        lines.append(f"| {r['id']} | {r['run']} | {r['web_voice_ms']:.0f} | {r['web_underrun_ms']:.0f} | {r['web_max_stall_ms']:.0f} | [{r['file']}]({(a.out/r['file']).resolve().as_uri()}) |")
    for run,k,reason in missing:lines.append(f'| {k} | {run} | — | — | — | {reason} |')
    (a.out/'README.md').write_text('\n'.join(lines)+'\n');print(len(rows),'written,',len(missing),'skipped')
if __name__=='__main__':main()
