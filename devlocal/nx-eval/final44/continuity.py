"""Timing of starvation events after verified sustained onset. Read-only archive processing."""
import json,sys,hashlib,statistics,math,collections
from pathlib import Path as P
from urllib.parse import urlsplit,unquote
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from final43.join import key,check,load,ends,line,table,sha

def events(a,z,v):
    # Clock starts at the first packet, with one 20 ms initial scheduling delay.
    first=v['timeline'][0][0]+20
    onset=a['file']['ms']; gaps=dict(a['gaps_sample_ms']); active={round(g['pcm_offset_ms']*24):g for g in z['gaps']}
    assert len(active)==len(z['gaps']) and active.keys()<=gaps.keys()
    out=[];delay=0
    for pos,dt in sorted(gaps.items()):
        when=first+delay+pos/24-onset
        if pos in active:
            g=active[pos]; assert abs(dt-g['gap_ms'])<.001 and (when+dt<=.001 or when>=-.001)
            out.append(dict(ms=round(when,4),duration=round(dt,4),part=g['part'],attempts=g['attempts'],text=g['text']))
        delay+=dt
    return out,first+delay+sum(n for _,_,n in v['timeline'])/48

def main(audit,bound,finish,out):
    assert __debug__ and not out.exists()
    files={P(__file__),P('final43/join.py')}; tables=[]
    for root in (audit,bound,finish):
        proof=root/'checksums.json'; files.add(proof); digest=load(proof); assert str(root/'rows.json') in digest
        for f,h in digest.items():check(P(f),h)
        source=[r for r in load(root/'rows.json') if not r.get('warmup')];idx={key(r):r for r in source};assert len(idx)==len(source);tables.append(idx)
    a,b,c=tables; assert a.keys()==b.keys()==c.keys()
    sections=collections.defaultdict(list);details=[];data=[]
    for k,x in a.items():
        y,z=b[k],c[k];assert x['source']==y['source']==z['source'] and x['observed']==y['observed']==z['observed']
        g=x['reference'];r=dict(scene=k[0],arm=k[1],id=k[2],source=x['source'],ms=g['ms'],play=g['playback'],fast=g['joint1000'],read=x['heard'] and y['edits']==0,edits=y['edits'],route=z['route'],gaps=[],input_exact=y['input_exact'])
        data.append(r);sections[k[:2]].append(r)
        if r['ms'] is None:continue
        u=urlsplit(x['source']);p=P(unquote(u.path));assert p.is_relative_to(P('runs').resolve());check(p,x['source_voice_sha256']);files.add(p)
        v=json.loads(p.read_text().splitlines()[int(u.fragment[1:])-1]);assert v['sha256']==k[3] and v['reply']==z['reply']
        gs,end=events(x,y,v);assert abs(sum(g['duration'] for g in gs)-z['stalls'])<.002
        if z['end'] is not None:assert abs(end+x['input_tail_ms']-z['end'])<.001
        r.update(gaps=gs,end=end+x['reference_tail_ms'],chars=z['chars'],audio=z['samples_ms'],first_boundary=y['first_ms'],pause=y['pause_ms'],retry=y['retries'],gap_ms=z['stalls'],final=v['final_ms']+x['reference_tail_ms'] if v['final_ms'] is not None else None)
        for t in gs:
            if t['duration']>300:details.append(line(k[0],k[1],f"[{k[2]}]({r['source']})",round(t['ms']),round(t['duration']),t['part'],t['attempts'],(t['text'] or '').replace('|','／').replace('\n',' ')[:25]))
    md=['# 起声后的音频连续性','','沿用完整窗首声、可还原的干净参考末音和实录末音。仅统计首末活动间的断供，不将原音自然停顿算成断流。以持续声为零点，按断流开始时刻分段。每栏是发生过该情形的轮数，一轮可以出现在多栏。首秒按实际可听范围统计，含短于一秒的答复。最后两列在计划分母中要求输入转写和输出回读均一致、播放合格，后一列还要求首声 ≤1 秒。无回读组标为缺测。','']+table(['场景','版本','可测 / 计划','首秒断流','首秒 >100 ms','首秒 >300 ms','一秒后 >300 ms','回读可比 / 一致','双向一致且播放合格','再限一秒'])
    finishrows=[]
    for (scene,arm),allrows in sections.items():
        rows=[r for r in allrows if r['ms'] is not None];known=[r for r in allrows if r['edits'] is not None];both=[r for r in rows if r['input_exact'] and r['read'] and r['play']]
        def n(low,high,limit):return sum(any(low<=t['ms']<high and t['duration']>limit for t in r['gaps']) for r in rows)
        md.append(line(scene,arm,f'{len(rows)} / {len(allrows)}',n(0,1000,0),n(0,1000,100),n(0,1000,300),n(1000,math.inf,300),f"{len(known)} / {sum(r['read'] for r in known)}",len(both) if known else '—',sum(r['fast'] for r in both) if known else '—'))
        for route in ['全部','model','local']:
            sub=[r for r in rows if route=='全部' or r['route']==route]
            if sub:finishrows.append(line(scene,arm,route,len(sub),*[ends([r[f] for r in sub if r[f] is not None]) for f in ['chars','audio','ms','final','end']],sum(r['fast'] for r in sub)))
    md+=['','## 终答消息、排播结束与回答长度','','各时长为中位数 / P95，单位 ms。终答为客户端接收最终消息的时刻，排播结束含尾静音。两者受回复字数和截尾影响。计入可测但播放失败的轮次。model 代表模型，local 代表本地规则。','']+table(['场景','版本','路径','可测','回复字数','音频时长','持续首声','终答消息','排播结束','合格且一秒内'])+finishrows+['','## 全部长断流','','first、later、inside、unknown 分别为第一处分句交界、后续分句交界、分句内部和无法定位。负的起点发生在短促初音之后、持续首声之前。尝试次数为断流后该分句的总尝试。','']+table(['场景','版本','编号','起点 ms','断流 ms','位置','尝试','相关文字'])+details
    out.mkdir();(out/'rows.json').write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=1));(out/'report.md').write_text('\n'.join(md)+'\n');files.update(out.iterdir());(out/'checksums.json').write_text(json.dumps({str(f):sha(f) for f in sorted(files)},indent=1));print(*md[6:6+len(sections)],sep='\n')
if __name__=='__main__':main(*map(P,sys.argv[1:]))
