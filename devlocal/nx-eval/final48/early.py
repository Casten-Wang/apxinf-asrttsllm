"""Audit any audible first response before the input ends, even if later cancelled."""
import json, hashlib, sys, wave
from pathlib import Path as P
import numpy as np
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from final47.clock import Inputs,Evidence,active,onsets,plus,tail
from final47.degraded import meta,NEG
from paced14.run import verify
from voice_report import MIX

def replay(data,packets,stop):
    # Integer time in units of 1/1200 ms. Incoming times recorded to 0.01 ms.
    end=None;pos=0;gaps=[];last=None
    for t,e,n in packets:
        t=round(t*1200);assert n>0 and n%2==0 and (last is None or last<=t);last=t
        if end is None: start=end=t+24000
        elif end<t:
            gaps.append((pos,t+24000-end));end=t+24000
        pos+=n//2;end+=n*25
    assert pos*2==len(data)
    limit=round(stop*1200) if stop is not None else end
    bins=active(np.frombuffer(data,'<i2'),240)
    def finish(i):return start+12000*(i+1)+sum(dt for p,dt in gaps if p<240*(i+1))
    played=[i for i in bins if finish(i)<=limit]
    _,first=onsets(played,start,gaps)
    return dict(onset=first,stop=stop,active_complete_ms=len(played)*10,queued_end=end/1200,
                first_packet=packets[0][0],n=len(packets),sha256=hashlib.sha256(data).hexdigest())

def analyze(v,root,files):
    timeline=v.get('timeline',[]);records=[]
    if not timeline:return records
    p=root/(v['tag']+'.wav');files.add(p)
    with wave.open(str(p),'rb') as w:
        assert w.getparams()[:3]==(1,2,24000);data=w.readframes(w.getnframes())
    assert len(data)==sum(t[2] for t in timeline)
    ids=list(dict.fromkeys(t[1] for t in timeline));assert v['multi_epoch']==(len(ids)>1)
    assert ids==sorted(ids) and [t[1] for t in timeline]==sorted(t[1] for t in timeline)
    for epoch in ids:
        rows=[t for t in timeline if t[1]==epoch];n=sum(t[2] for t in rows)
        if len(ids)>1: assert v['epoch_playback'][str(epoch)]['timeline']==rows
        stops=[t for t,e in v['events'] if e['epoch']>epoch or (e['epoch']==epoch and e['type']=='barge_in')]
        assert any(e['epoch']==epoch and t<=rows[0][0] for t,e in v['events'])
        cut=min(stops,default=None); assert cut is None or rows[-1][0]<=cut
        records.append(dict(epoch=epoch,**replay(data[:n],rows,cut)));data=data[n:]
    assert not data
    return records

def run(out,arms):
    assert __debug__ and not out.exists() and arms in (['B'],['B','F32'])
    files=set(map(P,[__file__,'final47/degraded.py','final47/clock.py','paced14/run.py','voice.py','voice_report.py','apps/Edge28/web/index.html','apps/B/web/index.html']))
    plan,cat,groups,noise,byhash=meta(files);ev=Evidence();inputs=Inputs(ev);rows=[]
    doc=['# 退化输入中的提前响应','','按音频包原到达顺序切开每轮 WAV，按轮重新缓冲 20 ms。收到高轮次事件时丢弃未播完的窗。只保留中断前完整的 10 ms 活动窗，50 ms 内至少 3 窗且中间无断流。时间单位 ms。用户末音优先用逐采样核对的参考，其他用输入波形。加噪另附干声对照。每个输入只取第一段达到条件的声音。分轮案例仅作诊断，不进入正式首声。','','|版本|用户输入|无转写|无包|有包无持续声|文件结束前有包|文件结束前持续声|用户末音前持续声|分轮|','|---|---:|---:|---:|---:|---:|---:|---:|---:|'];details=[]
    for arm in arms:
        labels,fit={'B':(('warm14B','wide41B'),'fitB03'),'F32':(('cycle32','wide41F'),'fitF32')}[arm]
        for scene,label,want in zip(['hard','extra'],labels,[MIX,plan['extra']]):
            root=P('runs',label+'-'+scene);f=root/'voice.jsonl';assert f.exists();verify(arm,label,fit,scene,False)
            files.update(root/k for k in ['voice.jsonl','sha.json','invocation.json','starts.jsonl']);files.add(P(root.name+'.log'))
            for i,v in enumerate(map(json.loads,f.read_bytes().splitlines()),1):
                key=v['id']
                if key not in want or key==NEG:continue
                assert v['sha256']==cat[key]['sha256'];a=inputs.measure(key);epochs=analyze(v,root,files)
                first=next((r['onset'] for r in epochs if r['onset'] is not None),None);packet=epochs[0]['first_packet'] if epochs else None
                dt=a['reference_tail_ms'];ref=plus(first,dt);source=f.resolve().as_uri()+f'#L{i}'
                row=dict(arm=arm,id=key,source=source,asr=v['asr'],error=v['error'],epochs=epochs,packet=packet,file=first,reference=ref,actual=plus(first,a['input_tail_ms']),tail=dt,noise_clean=plus(first,noise[key]['source_end_silence']) if key in noise else None)
                rows.append(row)
                if packet is not None and (packet<0 or len(epochs)>1 or first is None):
                    fmt=lambda t:'—' if t is None else f'{t:.2f}'
                    details.append('|'+ '|'.join([arm,f'[{key}]({source})',str(len(epochs)),*(fmt(t) for t in [packet,epochs[0]['stop'],first,dt,ref]),' / '.join(v['asr'])])+'|')
        subset=[r for r in rows if r['arm']==arm];assert len(subset)==len(set(r['id'] for r in subset))==98
        vals=[98,sum(not r['asr'] for r in subset),sum(not r['epochs'] for r in subset),sum(bool(r['epochs']) and r['file'] is None for r in subset),*[sum(r[k] is not None and r[k]<0 for r in subset) for k in ('packet','file','reference')],sum(len(r['epochs'])>1 for r in subset)]
        doc.append('|'+arm+'|'+'|'.join(map(str,vals))+'|')
    doc+=['','|版本|原始记录|轮数|首包|第一轮撤销|持续声相对文件末|尾静音|持续声相对用户末音|转写|','|---|---|---:|---:|---:|---:|---:|---:|---|',*details,'','计数有重叠。缺失保留在分母，单独的助手录音排除。这里的持续声是排播估计，未采集扬声器。过早出声意味着提问尚未结束，并不一定与说话人同时发声。']
    files.update(map(P,ev.hashes));out.mkdir();(out/'report.md').write_text('\n'.join(doc)+'\n');(out/'rows.json').write_text(json.dumps(rows,ensure_ascii=False,indent=1,allow_nan=False));files.update(out.iterdir());(out/'checksums.json').write_text(json.dumps({str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(files)},indent=1));print(*doc,sep='\n')
if __name__=='__main__':run(P(sys.argv[1]),sys.argv[2:])
