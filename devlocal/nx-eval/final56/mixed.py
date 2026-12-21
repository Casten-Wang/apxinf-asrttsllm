"""Only use PCM and transcripts previously tied to their capture hashes."""
import hashlib,json,math,sys,wave
from pathlib import Path as P
import numpy as np
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from final43 import codec_audit as c
from final53 import stack

def check():
    assert __debug__
    src=P('reports/codec50');out=P('reports/mixed56');c.verify(src);stack.smoke()
    f=src/'rows.json';g=c.load(f)['groups'];a,b=[z['rows'] for k,z in g.items() if k.startswith('clause')]
    assert [r['key'] for r in a]==[r['key'] for r in b] and len(a)==48
    (x,y),=[(x,y) for x,y in zip(a,b) if x['heard']!=y['heard']]
    assert x['key']==y['key']=='h_mix06' and x['gateway']==y['gateway'] and x['gateway']['attempts']==1
    assert x['packet_samples']==y['packet_samples'] and all(r['complete'] and not r['max_gap_ms'] and not r['rb_non_eos'] for r in (x,y))
    pcm=[];files={f,src/'checksums.json',P(__file__),P(stack.__file__),P(c.__file__),P('D43.json'),P('F32.json')}
    for r in (x,y):
        p=P(r['pcm']);assert c.sha(p)==r['sha256'];files.add(p);pcm.append(np.fromfile(p,'<i2'))
    u,v=pcm;assert len(u)==len(v)==74760
    diff=u.astype(float)-v;changed=np.flatnonzero(diff);snr=10*math.log10(sum(u.astype(float)**2)/sum(diff**2))
    health=stack.summarize(stack.D);files.update(map(P,health['sha256']));files.add(stack.D/'voice.jsonl')
    out.mkdir();clip=out/'h_mix06.wav';seq=u.tobytes()+bytes(36000)+v.tobytes()
    with wave.open(str(clip),'wb') as w:w.setparams((1,2,24000,0,'NONE','NONE'));w.writeframes(seq)
    with wave.open(str(clip),'rb') as w:assert w.readframes(w.getnframes())==seq and w.getframerate()==24000
    md=['# 中英混读差异复核','',f"网关 48 对中仅这句回读文本变化。两次均一次完成，实际提交相同文本「{x['gateway']['tts_text']}」。",'',f"- F32 回读为「{x['heard']}」",f"- D43 回读为「{y['heard']}」",'',f'两版均为 {len(u)/24:.0f} ms，分包位置一致，未检测到断流。前 {changed[0]/24:.1f} ms 的样本完全相同。全句有 {len(changed)} 个采样点变化，波形差异信噪比 {snr:.2f} dB。回读替换涉及同音字，未做人耳盲听，不能据此断定发音退步。', '',f'[原始音量对听]({clip.resolve().as_uri()}) 先 F32，间隔 750 ms 后 D43。', '',f"独立的 D43 三模型同驻短测完成 3 条，同输入、转写、回复、输出长度与 F32 一致，最低可用 {health['min_available_MiB']:.1f} MiB，峰温 {health['peak_C']:.2f}°C，新增交换 {health['extra_swap_MiB']:.2f} MiB。短测未使用这条混读输入。"]
    (out/'rows.json').write_text(c.dumps(dict(F32=x,D43=y,first_diff_sample=int(changed[0]),different_samples=len(changed),snr_db=snr,health=health)))
    (out/'report.md').write_text('\n'.join(md)+'\n');files.update(out.iterdir());(out/'checksums.json').write_text(c.dumps({str(f):c.sha(f) for f in sorted(files)}));c.verify(out);print(*md,sep='\n')
if __name__=='__main__':check()
