#!/usr/bin/env python3
import json, sys, wave
from pathlib import Path
import numpy as np

def load_pcm(p):
    x = np.frombuffer(Path(p).read_bytes(), dtype='<i2').astype(np.float32) / 32768.0
    return x

def f0_track(x, sr=24000, fmin=70, fmax=400, win=0.04, hop=0.01):
    n=int(win*sr); h=int(hop*sr); out=[]
    for i in range(0, max(0,len(x)-n), h):
        fr=x[i:i+n]
        if np.sqrt(np.mean(fr*fr))<0.015: continue
        fr=fr-fr.mean()
        nfft=1
        while nfft<2*n: nfft*=2
        F=np.fft.rfft(fr,nfft); ac=np.fft.irfft(F*np.conj(F),nfft)[:n]
        if ac[0]<=0: continue
        lo=int(sr/fmax); hi=min(int(sr/fmin),len(ac)-1)
        k=int(np.argmax(ac[lo:hi]))+lo
        if ac[k]/ac[0]>=0.35: out.append(sr/k)
    return np.array(out)

def centroid(x, sr=24000):
    n=512; h=256; vals=[]; w=np.hanning(n)
    for i in range(0, max(0,len(x)-n), h):
        fr=x[i:i+n]
        if np.sqrt(np.mean(fr*fr))<0.015: continue
        S=np.abs(np.fft.rfft(fr*w)); f=np.fft.rfftfreq(n,1/sr)
        vals.append((S*f).sum()/(S.sum()+1e-9))
    return float(np.median(vals)) if vals else float('nan')

def active_metrics(x, sr=24000):
    win=120  # 5ms
    w=x[:len(x)//win*win].reshape(-1,win)
    rms=np.sqrt(np.mean(w*w,axis=1))
    act=rms>0.010
    idx=np.flatnonzero(act)
    if not len(idx): return dict(lead5_ms=None,trail5_ms=None,maxgap_ms=None,active_ms=0)
    gaps=np.diff(idx)-1
    return dict(lead5_ms=int(idx[0]*5), trail5_ms=int((len(rms)-1-idx[-1])*5),
                maxgap_ms=int(gaps.max()*5) if len(gaps) else 0,
                active_ms=int(len(idx)*5))

def main():
    d=Path(sys.argv[1])
    summary=json.loads((d/'summary.json').read_text())
    for r in summary:
        i=r['i']; text=r['text']
        pcm_path=d/f'raw_{i:02d}.pcm'
        x=load_pcm(pcm_path) if pcm_path.exists() else np.array([])
        f=f0_track(x)
        am=active_metrics(x)
        med=np.median(f) if len(f) else float('nan')
        p10=np.percentile(f,10) if len(f) else float('nan')
        p90=np.percentile(f,90) if len(f) else float('nan')
        print(f"[{i:02d}] {r.get('status')} wall={r.get('wall_ms')}ms dur={len(x)/24:.0f}ms lead={am['lead5_ms']} trail={am['trail5_ms']} gap={am['maxgap_ms']} active={am['active_ms']} F0={med:5.1f} ({p10:5.1f}-{p90:5.1f}) C={centroid(x):5.0f} text={text!r}")

if __name__=='__main__':
    main()
