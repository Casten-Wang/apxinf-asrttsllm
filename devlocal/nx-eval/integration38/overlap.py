# coding: utf-8
"""Render actual input and queued response on a common timeline with cancellation."""
import sys,wave,json,hashlib,statistics
from pathlib import Path as P
import numpy as np
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from integration32.startup import check,load
D=24000
sha=lambda data:hashlib.sha256(data).hexdigest()

def read(d,r,key,rate):
    path=d/('recovery_'+r['id']+'_'+key+'.wav')
    with wave.open(str(path),'rb') as w:
        assert (w.getframerate(),w.getnchannels(),w.getsampwidth())==(rate,1,2)
        b=w.readframes(w.getnframes());assert sha(b)==r['files'][path.name]
    return np.frombuffer(b,'<i2')

def active(x):
    return np.mean((x[:len(x)//240*240].astype(float).reshape(-1,240)/32768)**2,axis=1)>.01**2

def measure(d,r):
    assert r['active_at_inject'] and r['follow_attempted']
    key=r['id'];injection=r['stages']['injection'];src=read(d,r,'inject',16000)
    assert src.nbytes==injection['bytes'] and sha(src.tobytes())==r['input_hashes']['injection']
    base=injection['start_ms']-500;pos=lambda t:round((t-base)*24)
    stop=r['follow_start_ms'];n=pos(stop);assert 0<n<24000*90
    left=np.zeros(n,dtype='<i2');end=12000+round(len(src)*1.5);assert end<n
    left[12000:end]=np.rint(np.interp(np.arange(end-12000)/1.5,np.arange(len(src)),src)).astype('<i2')
    head=0;old=r['story_epoch'];aid=r.get('response',{}).get('epoch');cut=r.get('cut_ms');cancel=r['inject_ms']+cut if cut is not None else None
    oldaudio=np.zeros_like(left);newaudio=np.zeros_like(left);cancelled=0
    for ep in [old]+([aid] if aid is not None and aid!=old else []):
        audio=read(d,r,'epoch'+str(ep),24000);offset=0
        for p in r['timeline']:
            if p['epoch']!=ep:continue
            count=p['nbytes']//2;start=p['begin_ms'];finish=p['end_ms'];natural=start+count/24
            final=max(start,min(natural,cancel)) if ep==old and cancel is not None else natural
            assert p['accepted'] and abs(finish-final)<1e-5 and start+1e-6>=head
            head=finish;cancelled+=natural-finish
            first=pos(start);last=min(n,first+count,pos(final));a=max(first,0)
            if last>a:
                dst=oldaudio if ep==old else newaudio
                dst[a:last]=audio[offset+a-first:offset+last-first]
            offset+=count
        assert offset==len(audio)
    assert abs(cancelled-(r.get('cancelled_queue_ms') or 0))<.001
    user=active(left);prev=active(oldaudio);after=active(newaudio);idx=np.flatnonzero(user)
    first=int(idx[0]) if len(idx) else None;last=int(idx[-1]) if len(idx) else None
    both=int(np.count_nonzero(user & prev))*10
    next_idx=np.flatnonzero(after);on=next((int(i) for i,j in zip(next_idx,next_idx[2:]) if j-i<=4),None)
    assert not np.any((oldaudio!=0)&(newaudio!=0));right=oldaudio+newaudio
    result=dict(id=key,positive=r['expect_cut'],sha=r['input_hashes']['injection'],notification=cut,old_and_user_ms=both,user_ms=int(user.sum())*10,cancelled_ms=cancelled,stale=r['stale_packets'],next_ok=r['follow_ok'],input_jitter_ms=injection['max_late_ms'],reply=(r.get('response') or {}).get('reply',''),asr=(r.get('response') or {}).get('asr',''),response_wait_ms=10*(on-last-1) if on is not None and last is not None else None)
    if result['positive']:assert first is not None and last is not None and both<=result['user_ms']
    return result,np.column_stack([left,right]).astype('<i2')

def main(root,out):
    assert __debug__ and not out.exists();files={P(__file__),root/'proof.json',root/'sha256.json'}
    for f in ('proof.json','sha256.json'):
        for path,h in load(root/f).items():check(P(path),h)
    groups=load(root/'plan.json')['scenarios']['recovery'];seen={};rows=[];summary=[];table=[];clips={}
    for arm,prefix in groups.items():
        d=P('runs',prefix+'-recovery');source=d/'recovery.jsonl';files.add(source);files.update(d.glob('*.wav'));seq=[]
        for line,r in enumerate(map(json.loads,source.read_text().splitlines()),1):
            score,clip=measure(d,r);score['arm']=arm;k=r['id'];rows.append(score);seq.append(score)
            if k!='echo':assert seen.setdefault(k,score['sha'])==score['sha']
            if not score['positive'] and score['notification'] is None:continue
            path=out/f'{arm}_{k}.wav';clips[path]=clip
            val=lambda x:'—' if x is None else str(round(x))
            reply=score['reply'].replace('|','／').replace('\n',' ')[:36]
            table.append(f"|{arm}|[{k}]({source.resolve().as_uri()}#L{line})|{'主动' if score['positive'] else '误停'}|{val(score['notification'])}|{score['old_and_user_ms']} / {score['user_ms']}|{val(score['cancelled_ms'])}|{val(score['response_wait_ms'])}|{score['asr']}|{reply}|[左右声道]({path.resolve().as_uri()})|")
        pos=[x for x in seq if x['positive']];assert len(pos)==4 and len(seq)==8
        values=lambda k:[x[k] for x in pos if x[k] is not None]
        median=lambda k:round(statistics.median(values(k))) if values(k) else '—'
        summary.append(f"|{arm}|{len(values('notification'))}/4|{sum(not x['positive'] and x['notification'] is not None for x in seq)}/4|{median('notification')}|{median('old_and_user_ms')} / {max(values('old_and_user_ms'))}|{median('response_wait_ms')} ({len(values('response_wait_ms'))}/4)|{sum(x['stale'] for x in seq)}|{sum(x['next_ok'] for x in seq)}/8|")
    md=['# 插话时双方重叠发声与恢复','',
         '每版 4 条主动插话、3 条附和及 1 条回声。除回声取自当次播放外，已核对各版注入内容相同。按恢复探针记录的排播和取消时间重建。每 10 ms 检查一次，双方 RMS 均超过满幅 1% 才计入重叠。通知从注入算起，接话等待从输入末个活动窗结束算到新回答持续出声。单位 ms。','',
        f"左声道为用户注入源，按发送开始时间对齐并从 16 kHz 线性插值到 24 kHz。右声道为排播估算，从注入前 500 ms 到下一问题前。最大实测发送迟到 {max(x['input_jitter_ms'] for x in rows):.2f} ms。未模拟声卡、回声消除或听者感知。只对主动插话和误停导出音频。后续轮通过只代表协议恢复。",'', '|版本|主动切断|误停|通知中位|重叠中位 / 最大|接话等待中位 (可测)|通知后旧包数|后续轮通过|',
        '|---|---|---|---|---|---|---|---|',*summary,'','|版本|注入|类型|通知|重叠 / 输入活动|撤销的排队音频|接话等待|转写|回复前 36 字|试听|',
        '|---|---|---|---|---|---|---|---|---|---|',*table]
    out.mkdir()
    for path,clip in clips.items():
        with wave.open(str(path),'wb') as w:w.setparams((2,2,24000,0,'NONE','NONE'));w.writeframes(clip.tobytes())
        with wave.open(str(path),'rb') as w:assert w.readframes(w.getnframes())==clip.tobytes()
    (out/'report.md').write_text('\n'.join(md)+'\n');(out/'rows.json').write_text(json.dumps(rows,ensure_ascii=False,indent=1,allow_nan=False));files.update(out.iterdir());(out/'checksums.json').write_text(json.dumps({str(f):sha(f.read_bytes()) for f in sorted(files)},indent=1));print(*summary,sep='\n')
if __name__=='__main__':main(*map(P,sys.argv[1:]))
