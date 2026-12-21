"""Rebuild nominal duplex playback in integer ticks and independently audit active bins."""
from pathlib import Path as P
import sys, json, wave, hashlib
import numpy as np
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from final48.early import analyze,Inputs,Evidence,meta,verify,plus
from final47.clock import sha,close
from readback.score import distance,norm

def render(x,v,d,epochs):
    # One tick = 1/1200 ms. 50 ticks per 24 kHz sample.
    n=round(len(x)*1.5);left=np.rint(np.interp(np.arange(n)*2/3,np.arange(len(x)),x)).astype('<i2')
    raw=b''
    if epochs:
        with wave.open(str(d/(v['tag']+'.wav')),'rb') as w:raw=w.readframes(w.getnframes())
    ends=[]; clips=[]; measured=[]
    for row in epochs:
        end=None;blocks=[];gaps=[];nt=0;stop=None if row['stop'] is None else round(row['stop']*1200)
        for arrival,epoch,size in v['timeline']:
            if epoch!=row['epoch']:continue
            t=round(arrival*1200)
            if end is None or end<t:
                if end is not None:gaps.append((t+24000-end)/1200)
                end=t+24000
            block=np.frombuffer(raw[:size],'<i2');raw=raw[size:];blocks.append(block)
            heard=len(block) if stop is None else min(len(block),max(0,(stop-end)//50))
            if heard:
                p=n+round(end/50);assert p>=0 and (not ends or p>=ends[-1]);ends.append(p+heard);clips.append((p,block[:heard]))
            nt+=heard;end+=50*len(block)
        pcm=np.concatenate(blocks);assert sha(pcm.tobytes())==row['sha256'] and close(end/1200,row['queued_end'])
        # Compare with a per-sample clock, using complete bins only.
        stamps=[]
        for arrival,epoch,size in v['timeline']:
            if epoch!=row['epoch']:continue
            at=round(arrival*1200);pos=stamps[-1][-1]+50 if stamps else at-1
            stamps.append((at+24000 if pos<at else pos)+50*np.arange(size//2,dtype=np.int64))
        ts=np.concatenate(stamps);assert stop is None or nt==int(np.sum(ts+50<=stop))
        bins=np.flatnonzero(np.mean(pcm[:nt//240*240].astype(float).reshape(-1,240)**2,axis=1)>(327.68**2))
        assert len(bins)*10==row['active_complete_ms']
        first=next((ts[i*240]/1200 for i,k in zip(bins,bins[2:]) if k-i<=4 and ts[k*240+239]-ts[i*240]==((k-i)*240+239)*50),None)
        assert close(first,row['onset']);measured.append(dict(**row,played_ms=nt/24,discarded_ms=(len(pcm)-nt)/24,worst_before_cut=max(gaps,default=0) if stop is None else None))
    assert not raw
    audio=np.zeros((max([n]+ends),2),'<i2');audio[:n,0]=left
    for i,s in clips:audio[i:i+len(s),1]=s
    return audio,measured

def evaluate(v,d,inputs,files):
    key=v['id'];x=inputs.pcm(key);assert sha(x.tobytes())==v['sha256']
    audio,epochs=render(x,v,d,analyze(v,d,files));tail=inputs.measure(key)['reference_tail_ms']
    first=next((z['onset'] for z in epochs if z['onset'] is not None),None)
    text=norm(''.join(v['asr']));ref=norm(v['ref']);clauses=[e for _,e in v['events'] if e['type']=='tts_clause']
    return audio,dict(id=key,asr=v['asr'],reply=v['reply'],ref=v['ref'],epochs=epochs,late=v['late_ms'],tail=tail,first=plus(first,tail),packet=epochs[0]['first_packet'] if epochs else None,final_epoch=plus(epochs[-1]['onset'],tail) if epochs else None,exact=len(v['asr'])==1 and text==ref,edits=distance(ref,text),chars=len(ref),error=v['error'],triggers=[e.get('trigger') for _,e in v['events'] if e['type']=='asr_final'],fail=sum(bool(e.get('failed') or e.get('tail_cut')) for e in clauses),wav=sha(audio.tobytes()))

def run(out,mode):
    assert __debug__ and not out.exists();files={P(__file__),P('final48/early.py'),P('final47/clock.py'),P('final47/degraded.py'),P('readback/score.py')};ev=Evidence();inputs=Inputs(ev)
    plan,cat,groups,noise,byhash=meta(files)
    targets='gap_900ms_at450ms_w00_weather gap_1000ms_at850ms_w03_fruits noise_white_s00_w_10s drop_w00_weather_400p300ms reverb_rt80_w00_weather'.split()
    if mode=='pause':
        from final49 import pause
        pause.execute('verify');files.add(P('final49/pause.py'));batches={'F32':['pause49F'],'P49':['pause49P']};keys=pause.ids
    else:
        batches={'B':['warm14B-hard','wide41B-extra'],'F32':['cycle32-hard','wide41F-extra']};keys=targets
        if mode=='B':del batches['F32']
        elif mode=='extra':
            batches={a:[b[-1]] for a,b in batches.items()};keys=[k for k in targets if k in plan['extra']]
        else:assert mode=='all'
    records=[];clips={};lines=['# 用户停顿与助手抢答复听','','左侧为输入，右侧为按收包时刻排播的助手，均为 24 kHz。输入按标称采样率对齐最后一次发送，未逐帧修正发送抖动。右侧初始和队列耗尽时缓冲 20 ms，撤销时只保留已经播出的完整样本。首包相对输入文件末尾，持续声相对估计用户末音，单位 ms。负值代表提前，空项代表无持续声。末轮指最后有音频包的轮次。此为重建，未录制扬声器。','','|版本|输入及录音|首包|首次持续声|末轮持续声|转写|原始记录|','|---|---|---:|---:|---:|---|---|'];fmt=lambda t:'—' if t is None else f'{t:.1f}'
    for arm,labels in batches.items():
        seen=set()
        for label in labels:
            d=P('runs',label);f=d/'voice.jsonl';assert f.exists()
            if mode!='pause':verify(arm,*[label.split('-')[0],{'B':'fitB03','F32':'fitF32'}[arm],label.split('-')[1]],False)
            files.update([f,d/'starts.jsonl',d/'invocation.json',d/'sha.json',P(label+'.log')])
            for i,v in enumerate(map(json.loads,f.read_bytes().splitlines()),1):
                k=v['id']
                if k not in keys:continue
                assert k not in seen and v['ref']==cat[k]['ref'];seen.add(k);audio,r=evaluate(v,d,inputs,files);r.update(arm=arm,source=f.resolve().as_uri()+f'#L{i}')
                if k in noise:r['dry_first']=plus(r['first'],noise[k]['source_end_silence']-r['tail'])
                records.append(r);dest=out/(arm+'_'+k+'.wav');clips[dest]=audio
                lines.append(f"|{arm}|[{k}]({dest.resolve().as_uri()})|{fmt(r['packet'])}|{fmt(r['first'])}|{fmt(r['final_epoch'])}|{' / '.join(r['asr'])}|[事件]({r['source']})|")
        assert seen==set(keys)
    lines+=['',f"最大发送迟到 {max(r['late'] for r in records):.2f} ms。起音和撤销已用逐样本时钟复算。按轮保留的声音时长、撤销后未播时长、识别与回复见[记录]({(out/'rows.json').resolve().as_uri()})。"]
    out.mkdir()
    for p,data in clips.items():
        with wave.open(str(p),'wb') as w:w.setparams((2,2,24000,0,'NONE','NONE'));w.writeframes(data.tobytes())
        with wave.open(str(p),'rb') as w:assert w.readframes(w.getnframes())==data.tobytes()
    (out/'report.md').write_text('\n'.join(lines)+'\n');(out/'rows.json').write_text(json.dumps(records,indent=1,ensure_ascii=False,allow_nan=False));files.update(map(P,ev.hashes));files.update(out.iterdir());(out/'checksums.json').write_text(json.dumps({str(f):sha(f.read_bytes()) for f in sorted(files)},indent=1));print(len(records),'verified')
if __name__=='__main__':run(P(sys.argv[1]),sys.argv[2])
