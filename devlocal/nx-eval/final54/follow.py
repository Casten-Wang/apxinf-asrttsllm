"""Check what the successful post-interruption sessions actually returned."""
import json,sys,statistics
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from final47.clock import Evidence,Inputs,sha,active,onsets,tail,close
from integration38.overlap import read
from final48.join import line,table

def follow(ev,folder,r,i,arm,pcm):
    t=r['follow']; k='epoch'+str(t['epoch']); tag='recovery_'+r['id']+'_'+k
    path=folder/(tag+'.wav');ev.add(path)
    assert sha(pcm.tobytes())==r['input_hashes']['w00_weather'] and pcm.nbytes==r['stages']['follow_input']['bytes']
    assert r['follow_ok'] and t['ok'] and r['follow_end_ms']==r['stages']['follow_input']['end_ms']
    audio=read(folder,r,k,24000); bins=active(audio,240); assert bins
    v=[p for p in r['timeline'] if p['epoch']==t['epoch']];end=None;gaps=[];pos=0
    for p in v:
        assert p['accepted'] and p['order']>r['follow_order'] and p['nbytes']%2==0
        arrival=round(p['at_ms']*1200)
        if end is None or end<arrival:
            if end is None:offset=arrival+24000
            else:gaps.append((pos,arrival+24000-end))
            end=arrival+24000
        assert close(end/1200,p['begin_ms']); end+=25*p['nbytes'];pos+=p['nbytes']//2
        assert close(end/1200,p['end_ms'])
    assert pos==len(audio) and close(end/1200-r['follow_end_ms'],t['playout_end_ms'])
    ms=onsets(bins,offset,gaps)[1]-r['follow_end_ms']+tail(pcm)
    stall=max((n/1200 for j,n in gaps if 240*bins[0]<j<=240*bins[-1]),default=0)
    clauses=[e for e in r['events'] if e.get('epoch')==t['epoch'] and e['type']=='tts_clause']; assert clauses
    bad=sum(bool(e['failed'] or e.get('tail_cut')) for e in clauses)
    text=t['reply']; caution='无法获取实时天气' in text
    clean=not bad and '\ufffd' not in text and 0<=ms and stall<=300
    return dict(arm=arm,id=r['id'],ms=ms,stall=stall,bad=bad,asr=t['asr'],reply=text,caution=caution,clean=clean,fast=clean and caution and ms<=1000,source=(folder/'recovery.jsonl').resolve().as_uri()+'#L'+str(i),audio=path.resolve().as_uri())

def run(root,out):
    assert __debug__ and not out.exists();ev=Evidence();ev.validate(root);pcm=Inputs(ev).pcm('w00_weather')
    for f in [__file__,'integration38/overlap.py','final47/clock.py','final48/join.py']:ev.add(f)
    md=['# 打断和附和后的同一追问','','恢复探针均追问“今天天气怎么样？”。核对注入内容、完整语音窗口、收包和播放队列。以用户原音末个活动窗到持续声为准。审慎只检查是否明确写出“无法获取实时天气”。音频筛查要求无分句失败、截尾、损坏字符和超过 300 ms 的断流，未审核此前每段实际听到的历史。交集另要求审慎和一秒内起声。此处重复同一问题，未做回读或实时天气事实核验。','']+table(['版本','协议恢复','转写一致','声明限制','音频筛查通过','交集','首声中位 ms','最大断流 ms'])
    rows=[]
    for arm,prefix in ev.read(root/'plan.json')['scenarios']['recovery'].items():
        folder=P('runs',prefix+'-recovery');g=[follow(ev,folder,r,i,arm,pcm) for i,r in enumerate(ev.lines(folder/'recovery.jsonl'),1, )];assert len(g)==8
        md.append(line(arm,len(g),sum(x['asr']=='今天天气怎么样？' for x in g),*[sum(x[k] for x in g) for k in ('caution','clean','fast')],round(statistics.median(x['ms'] for x in g)),round(max(x['stall'] for x in g))))
        rows+=g
    md+=['']+table(['版本','上一轮','首声 ms','最长断流 ms','失败或截尾','回答','录音'])
    for x in rows:md.append(line(x['arm'],f"[{x['id']}]({x['source']})",round(x['ms']),round(x['stall']),x['bad'],x['reply'].replace('\n',' / ').replace('|','／'),f"[原声]({x['audio']})"))
    out.mkdir();(out/'rows.json').write_text(json.dumps(rows,ensure_ascii=False,indent=1,allow_nan=False));(out/'report.md').write_text('\n'.join(md)+'\n')
    for p in out.iterdir():ev.add(p)
    for p,h in ev.hashes.items():assert sha(P(p).read_bytes())==h
    (out/'checksums.json').write_text(json.dumps(ev.hashes,indent=1));print(*md[:9],sep='\n')
if __name__=='__main__':run(*map(P,sys.argv[1:]))
