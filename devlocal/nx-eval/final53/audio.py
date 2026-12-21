"""Compare archived synthesis at sample offsets and export level-preserving sequential listening pairs."""
from pathlib import Path as P
import sys,math,wave,statistics as st
import numpy as np
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from final43 import codec_audit as c


def compare(mode,out):
    assert __debug__ and mode in c.PATHS and not out.exists()
    files={P(__file__),P(c.__file__),P('resources.py'),P('playout.py')}
    corpus=c.frozen(files,False)
    data=[]
    for arm,paths in c.ARMS.items():
        name=paths[list(c.PATHS).index(mode)]
        env,health=c.audit_run(name,arm,'tts/thermal.py '+mode,files)
        base=P('runs',name);raw=c.load(base/'results.json')
        assert raw['texts']==c.a.heldout.mapping(corpus,'text')
        assert [r['key'] for r in raw['rows']]==list(raw['texts']) and len(raw['rows'])==48
        data.append((base,raw['rows'],health))
    pairs=[];clips={};signal=error=total=change=0
    for item,a,b in zip(corpus['items'],data[0][1],data[1][1]):
        key=item['key'];assert key==a['key']==b['key']
        pcm=[];metrics=[]
        for (base,_,_),r in zip(data,(a,b)):
            path=base/'pcm'/(key+'_0.pcm');files.add(path);assert c.sha(path)==r['sha256']
            x=np.fromfile(path,'<i2');assert len(x)==sum(r['packet_samples'])==r['samples']
            assert len(r['packet_samples'])==len(r['arrivals_ms']) and r['round']==0
            metrics.append(dict(c.windows(x,r),first=r['first_ms'],total=r['total_ms'],samples=len(x),pcm=str(path)))
            pcm.append(x)
        x,y=pcm;matched=len(x)==len(y);snr=None
        if matched:
            ref=float(np.sum(x.astype(float)**2));err=float(np.sum((x.astype(float)-y)**2))
            signal+=ref;error+=err;change+=int(np.count_nonzero(x!=y));total+=len(x)
            if err and ref and min(m['active_ms'] for m in metrics)>=100:
                snr=10*math.log10(ref/err);clips[key]=pcm
        pairs.append(dict(key=key,text=item['text'],equal_length=matched,snr_db=snr,F32=metrics[0],D43=metrics[1]))
    report=['# '+c.PATHS[mode]+'合成逐样本核对','','两版各 48 句，计入失败和静音的请求耗时。只在同长度录音中比较同一位置，不对齐、不裁剪、不作增益调整。低信噪比表示相对原波形差异较大，无法据此给自然度或读音打分。','',f'等长 {sum(r["equal_length"] for r in pairs)}/48，改变 {change}/{total} 个采样点，整体差异信噪比 {10*math.log10(signal/error):.2f} dB。','']
    for k,title in [('first','首包'),('total','总耗时')]:
        u,v=[[r[arm][k] for r in pairs] for arm in c.ARMS];assert all(n is not None for n in u+v)
        delta=[b-a for a,b in zip(u,v)]
        report.append(f'- {title}中位数 {st.median(u):.2f} → {st.median(v):.2f} ms，配对中位差 {st.median(delta):+.2f} ms，缩短 {sum(d<0 for d in delta)}/48 句。')
        if k=='total':report.append(f'- 累计耗时 {sum(u)/1000:.3f} → {sum(v)/1000:.3f} 秒。')
    report+=['','## 差异较大的五组原声','','两版各有至少 100 ms 活动窗，按差异信噪比从低到高选择。每个文件先放 F32，静音 0.75 秒后放 D43。只含收到的原音，未插入传输断流。','']
    out.mkdir()
    for r in sorted((r for r in pairs if r['snr_db'] is not None),key=lambda r:r['snr_db'])[:5]:
        key=r['key'];p=out/(key+'.wav');x,y=clips[key];seq=x.tobytes()+bytes(36000)+y.tobytes()
        with wave.open(str(p),'wb') as w:
            w.setparams((1,2,24000,0,'NONE','NONE'));w.writeframes(seq)
        with wave.open(str(p),'rb') as w:assert w.readframes(w.getnframes())==seq and w.getframerate()==24000
        report.append(f"- [{r['text']}]({p.resolve().as_uri()}) {r['snr_db']:.2f} dB")
    (out/'report.md').write_text('\n'.join(report)+'\n');(out/'rows.json').write_text(c.dumps(dict(rows=pairs,health=[d[2] for d in data])))
    files.update(out.iterdir());(out/'checksums.json').write_text(c.dumps({str(f):c.sha(f) for f in sorted(files)}));c.verify(out);print(*report,sep='\n')

if __name__=='__main__':compare(sys.argv[1],P(sys.argv[2]))
