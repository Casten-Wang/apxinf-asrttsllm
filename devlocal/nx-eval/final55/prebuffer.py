"""Offline sensitivity analysis for first-clause buffering on intact multi-clause replies."""
from pathlib import Path as P
import sys,json,wave,statistics
from urllib.parse import unquote,urlsplit
import numpy as np
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from final47.clock import active,onsets,sha,close,scored,plus
from final50.coverage import load_checked,NEG,table,line
from final48.join import sha as digest


def replay(timeline,bins,size):
    pos=0;end=None;gaps=[]
    for time,_,n in timeline:
        t=round(time*1200);assert n>0 and n%2==0
        if end is None:offset=end=t+24000
        elif t>end:
            gaps.append((pos,t+24000-end));end=t+24000
        end+=n*25;pos+=n//2
    assert size==pos*2
    _,onset=onsets(bins,offset,gaps)
    stalls=[(p,dt/1200) for p,dt in gaps if bins[0]*240<p<=bins[-1]*240]
    return dict(onset=onset,all_gaps=[[p,dt/1200] for p,dt in gaps],worst=max([d for p,d in stalls],default=0),total=sum(d for p,d in stalls),early=sum(d for p,d in stalls if p<24000))


def split(timeline,wait,first_ms,target):
    t,e,n=timeline[0];m=first_ms*48
    advance=max(0,wait-max(0,target-20-first_ms))
    assert 0<m<n and advance<=wait
    return [[t-advance,e,m],[t,e,n-m]]+timeline[1:]


def estimate(r,proof):
    u=urlsplit(r['source']);p=P(unquote(u.path));assert p.is_relative_to(P('runs').resolve()) and u.scheme=='file'
    assert digest(p)==r['source_voice_sha256'];proof[p]=digest(p)
    v=json.loads(p.read_bytes().splitlines()[int(u.fragment[1:])-1]);assert all(v[k]==r[k] for k in ['id','sha256','eos'])
    w=(v.get('metrics') or {}).get('tts_prebuffer_ms');z=r['reference'];ms=z['ms']
    out=dict(id=r['id'],source=r['source'],wait=w,ms=ms,play=z['playback'],joint=z['joint1000'],possible=bool(z['playback'] and ms>1000 and w is not None and ms-w<=1000),modes={})
    if not r['observed']:
        assert not out['play'];return out
    f=p.parent/(v['tag']+'.wav');proof[f]=digest(f)
    with wave.open(str(f),'rb') as audio:
        assert audio.getparams()[:3]==(1,2,24000);pcm=audio.readframes(audio.getnframes())
    assert sha(pcm)==r['pcm_sha256'];x=np.frombuffer(pcm,'<i2');bins=active(x,240)
    timeline=v['timeline'];assert len({e for _,e,n in timeline})==1
    base=replay(timeline,bins,len(pcm));tail=r['reference_tail_ms']
    assert base['all_gaps']==r['gaps_sample_ms'] and close(base['worst'],r['max_stall_ms'])
    assert scored(plus(base['onset'],tail),not r['playback_exclusions'])==z
    out.update(base=base,pcm_sha256=sha(pcm))
    if w is None or w<=5 or ms is None:return out
    # Conditional on the observed 160 / 240 ms native cadence. Never infer a
    # device timestamp from frame sizes. Move only by measured gateway wait.
    n=timeline[0][2];assert n%240==0;first=n//48-240
    assert 0<first<150 and timeline[1][2]>0
    b=active(x[:n//2],120);assert b[0]==6 and b[3]-b[0]<10 and (b[3]+1)*5<=first
    assert max(np.diff(b))<=36 and n//240-b[-1]<=36
    clause=next(e for _,e in v['events'] if e['type']=='tts_clause')
    assert clause['attempts']==1 and clause['audio_ms']>n/48 and not clause['failed']
    out.update(first_assumed=first,text=clause['text'])
    for name,target in [('now',0),('timer170',170),('timer200',200)]:
        packets=split(timeline,w,first,target);offset=0;parts=[]
        for _,_,size in packets:parts.append(pcm[offset:offset+size]);offset+=size
        assert b''.join(parts)==pcm and offset==len(pcm)
        q=replay(packets,bins,len(pcm));eligible=not set(r['playback_exclusions'])-{'长断流'} and q['worst']<=300
        q.update(scored(plus(q['onset'],tail),eligible));q['advance']=ms-q['ms'];out['modes'][name]=q
    return out


def verify_native(proof):
    direct=P('runs/hold33F32');f=direct/'results.json';proof[f]=digest(f);rows=json.loads(f.read_bytes())['rows'];assert len(rows)==48
    for r in rows:
        lens=r['packet_samples'];assert lens[0]==3840 and set(lens[1:-1])<={5760} and lens[-1] in [1920,3840,5760]
    supply=set();settings=set()
    for d in [direct]+[P('runs',s) for s in ('cycle32-turns','cycle32-common','cycle32-hard','wide41F-extra')]:
        for f in (d/'env.json',d/'sha.json'):proof[f]=digest(f)
        cfg=json.loads((d/'env.json').read_bytes());hashes=json.loads((d/'sha.json').read_bytes());supply.add(hashes[cfg['TTS_LIB_DIR']+'/apxinf_py.so'])
        settings.add(tuple(cfg[k] for k in ['APXINF_QWEN3TTS_STREAM_FRAMES','APXINF_QWEN3TTS_MAX_WINDOW','APXINF_QWEN3TTS_CODEC_OVERLAP']))
        assert cfg['EDGE_TTS_PREBUFFER_MS']=='150' and cfg['TTS_STREAM_QUIET']==cfg['TTS_CONFIRM_ONSET']=='1'
        for file in ['apps/Edge28/gateway/session_orchestrator.py','apps/Edge28/workers/qwen3_tts_server.py']:
            path=P(file);proof[path]=digest(path);assert [v for k,v in hashes.items() if k.endswith('/'+file)]==[proof[path]]
    assert len(supply)==1 and settings=={('2','3','0')}
    return sum(len(r['packet_samples'])-2 for r in rows)


def run(out):
    assert __debug__ and not out.exists();proof={p:digest(p) for p in [P(__file__),P('final47/clock.py'),P('final50/coverage.py'),P('final48/join.py'),P('final47/degraded.py')]}
    native=verify_native(proof);data={};seen={}
    for title,folder,count in [('常规','common48Clock',25),('对话','split50Clock',24),('困难','hard49Clock',44),('附加','extra49Clock',86)]:
        rows=[r for r in load_checked(folder,proof) if r['arm']=='F32' and not r['warmup'] and r['id']!=NEG];assert len(rows)==count
        data[title]=[estimate(r,proof) for r in rows];seen.update({a['source']:a for a in data[title]})
    degraded=[r for r in load_checked('degraded49',proof)['user'] if r['arm']=='F32'];assert len(degraded)==98
    data.pop('附加');data['退化']=[]
    for r in degraded:
        q=seen[r['source']];assert all(r[k]==q[k] for k in ['id','ms','play','joint']);data['退化'].append(q)
    assert len(seen)==179 and sum(bool(r['modes']) for r in seen.values())==11
    md=['# F32 首句缓冲与全句连续性','','原始网关等待按首块进入缓冲到合并发送前的墙钟差计。保留全部正例，缺失不计通过。困难与退化重叠 12 条。使用主表的末音口径。潜在新增假定可将整段等待从原始首声扣除，且后续播放质量无变化，只看原本播放合格的超时回答。','']+table(['场景','分母','有等待记录','等待 >5 ms','可复算 >5 ms','最长等待 ms','原限时通过','潜在新增'])
    for k,rs in data.items():
        waits=[r['wait'] for r in rs if r['wait'] is not None];md.append(line(k,len(rs),len(waits),sum(w>5 for w in waits),sum(bool(r['modes']) for r in rs),max(waits),sum(r['joint'] for r in rs),sum(r['possible'] for r in rs)))
    md+=['','## 只改变首块发送时刻的条件模拟','',f'同一库、相同分帧参数的 48 条直连记录，首包均为 160 ms，其后 {native} 个非尾包均为 240 ms。假设整机合并包末段也是完整的 240 ms，其余为经网关处理的首块。校验首块已有四个活动窗、首句仍有后续包、一次合成成功。原日志没有合并前逐包时间，分界和提前效果属于估算。首块最多提前实际缓冲等待，其他包仍按实录到达，客户端起播和重启加 20 ms，原始 PCM 拼回后逐字节相等。未模拟调度变化、额外网络开销或提前恢复语言模型。','','立即转发与两个定时策略对比。定时额外等待为目标减 20 ms 再减首块时长，最短零，最多等到原包发送。仅模拟等待超过 5 ms、可计时的 11 条唯一记录。首秒断流按前一秒 PCM 内的实际供音缺口累计。增减按同一条相对原始回放。','']+table(['方案','首声平均提前 ms','首秒断流累计 ms','全句断流累计 ms','单次最长 ms','新增断流回答','播放合格','限时增 / 失'])
    subset=[r for r in seen.values() if r['modes']]
    for mode in ['base','now','timer170','timer200']:
        a=[dict(r['base'],advance=0,playback=r['play'],joint1000=r['joint']) if mode=='base' else r['modes'][mode] for r in subset]
        new=sum(not r['base']['total'] and s['total']>0 for r,s in zip(subset,a));gain=sum(not r['joint'] and s['joint1000'] for r,s in zip(subset,a));loss=sum(r['joint'] and not s['joint1000'] for r,s in zip(subset,a))
        md.append(line(mode,round(statistics.mean(s['advance'] for s in a),1),*[round(sum(s[k] for s in a),1) for k in ('early','total')],round(max(s['worst'] for s in a),1),new,sum(s['playback'] for s in a),f'{gain} / {loss}'))
    md+=['','## 逐条复算','','各格为用户末音至持续出声 / 最长断流，单位 ms。','']+table(['输入','首句','实等','推定首块','原记录','立即','目标 170','目标 200'])
    for r in subset:
        md.append(line(f"[{r['id']}]({r['source']})",r['text'],r['wait'],r['first_assumed'],f"{r['ms']:.1f} / {r['base']['worst']:.1f}",*[f"{v['ms']:.1f} / {v['worst']:.1f}" for v in r['modes'].values()]))
    out.mkdir();(out/'report.md').write_text('\n'.join(md)+'\n');(out/'rows.json').write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=1));proof.update({p:digest(p) for p in out.iterdir()});(out/'checksums.json').write_text(json.dumps({str(p):h for p,h in proof.items()},indent=1));print(*md,sep='\n')

if __name__=='__main__':run(P(sys.argv[1]))
