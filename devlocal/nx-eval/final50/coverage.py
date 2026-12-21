"""Distributions over all planned positive inputs, plus text-stratified sensitivity."""
import json,sys,collections,statistics
from pathlib import Path as P
from urllib.parse import urlsplit,unquote
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from final48.join import check,load,line,table,sha
from final47.degraded import NEG
ARMS=('B','F32');limits=[350,750,1000,1500,2000]

def load_checked(folder,proof):
    d=P('reports',folder);f=d/'checksums.json'; rs=d/'rows.json';manifest=load(f);assert str(rs) in manifest
    for p,h in manifest.items():check(P(p),h)
    proof[f]=sha(f);proof[rs]=sha(rs);return load(rs)

def passes(r,t):return bool(r['play'] and r['ms'] is not None and 0<=r['ms']<=t)

def pairs(rows,n,proof):
    group=collections.defaultdict(dict)
    for r in rows:
        if r['arm'] not in ARMS:continue
        i=r['id'];assert i!=NEG and r['arm'] not in group[i]
        assert r['joint']==passes(r,1000) and r['fast']==(r['exact'] and r['joint'])
        assert not r['joint'] or (len(r['asr'])==1 and not r['long'])
        u=urlsplit(r['source']);p=P(unquote(u.path));assert u.scheme=='file' and p.is_relative_to(P('runs').resolve())
        v=json.loads(p.read_bytes().splitlines()[int(u.fragment[1:])-1]);proof[p]=sha(p)
        assert all(v[k]==r[k] for k in ['id','eos','sha256','ref','asr']);r['reply']=v['reply'] or '';group[i][r['arm']]=r
    assert len(group)==n
    for g in group.values():
        assert set(g)==set(ARMS) and len({(v['sha256'],v['eos'],v['ref']) for v in g.values()})==1
    return [(g['B'],g['F32']) for g in group.values()]

def pct(x):return f'{100*x:.1f}%'
def count(g,key):return sum(r[key] for r in g)
def pair_stats(ps,key):
    both=sum(a[key] and b[key] for a,b in ps);gain=sum(not a[key] and b[key] for a,b in ps);loss=sum(a[key] and not b[key] for a,b in ps)
    assert both+loss==count([a for a,b in ps],key) and both+gain==count([b for a,b in ps],key)
    return [both,gain,loss,len(ps)-both-gain-loss]

def sensitivity(ps):
    by=collections.defaultdict(list)
    for a,b in ps:by[a['ref']].append((a,b))
    items=sorted(by.items(),key=lambda z:-len(z[1])); assert [len(p) for _,p in items]==[48,17,9,7,6,3,2,2,2,2]
    assert items[0][0].startswith('今天天气') and '水果' in items[1][0]
    lines=['','## 相同文本的权重','','按 10 种原句分别计分。每格为 B / F32 通过数。限时要求播放合格且在一秒内起声，末列再要求一次转写完全一致。']+table(['原句','条数','转写一致','播放合格','限时','限时且转写一致'])
    for text,ls in items:
        lines.append(line(text,len(ls),*[' / '.join(str(count(arm,k)) for arm in zip(*ls)) for k in ['exact','play','joint','fast']]))
    lines+=['','将每个原句内部的通过率等权平均。后两组逐条统计，用来检查前两类的影响。各原句的退化条件不均衡，等权结果只作敏感性分析。','']+table(['权重','版本','转写一致','播放合格','限时','限时且转写一致'])
    for weight,groups in [('逐条 98 条',[ps]),('10 类等权',list(by.values())),('去天气 50 条',[[p for _,ls in items[1:] for p in ls]]),('再去水果 33 条',[[p for _,ls in items[2:] for p in ls]])]:
        for j,arm in enumerate(ARMS):
            lines.append(line(weight,arm,*[pct(statistics.mean(count([p[j] for p in group],k)/len(group) for group in groups)) for k in ['exact','play','joint','fast']]))
    lines+=['','## 一秒内播放且转写一致的得失','','相同原句、同一音频摘要和相同结束方式逐条配对。最后一列仅列未通过版的首声或排除项，可能同时存在多个问题。','']+table(['输入','通过版','未通过版的证据'])
    for a,b in ps:
        if a['fast']==b['fast']:continue
        u,v=(a,b) if a['fast'] else (b,a);reasons=list(v['exclusions']);
        if not v['exact']:reasons.append('非单次准确转写')
        if v['ms'] is not None:reasons.append(f"{v['ms']:.1f} ms")
        lines.append(line(f"[{a['id']}]({u['source']})",u['arm'],f"[{'、'.join(reasons) or '无计时'}]({v['source']})"))
    return lines

def run(out,pilot):
    assert __debug__ and not out.exists();proof={P(__file__):sha(P(__file__)),P('final48/join.py'):sha(P('final48/join.py'))}
    cases={'常规':pairs(load_checked('common48Join',proof),25,proof),'对话':pairs(load_checked('turn43Join',proof),24,proof)}
    if not pilot:
        cases['困难']=pairs(load_checked('hard49Join',proof),44,proof);d=load_checked('degraded49',proof);e=load_checked('early49',proof)
        cases['退化']=pairs(d['user'],98,proof);early={(r['arm'],r['id']):r for r in e};assert len(early)==196
        for pair in cases['退化']:
            for r in pair:
                ep=early[r['arm'],r['id']];assert ep['source']==r['source'] and r['asr']==ep['asr']
                if len(ep['epochs'])!=1 or ep['reference'] is None or ep['reference']<0:assert not r['play'],r['id']
                if r['ms'] is not None:assert abs(r['ms']-ep['reference'])<.02
        assert len({p[0]['id'] for p in cases['困难']}&{p[0]['id'] for p in cases['退化']})==12
    md=['# 不同等待时限下的完整播放','','各组保留全部计分输入，扣除建历史轮。下表统计从用户末音起，在规定时间内开始持续出声、全程通过播放检查的条数。分句失败、截尾、长断流、历史异常、未回应和抢答不能通过。语义另评。场景有重合，不相加。','']+table(['场景','版本','计划','≤350 ms','≤750 ms','≤1 s','≤1.5 s','≤2 s','不限时'])
    for k,ps in cases.items():
        for arm,g in zip(ARMS,zip(*ps)):
            nums=[sum(passes(r,t) for r in g) for t in limits]+[count(g,'play')];assert nums==sorted(nums)
            md.append(line(k,arm,len(g),*nums))
    md+=['','## 按相同输入逐条比较','','新增指 B 失败、F32 通过，失去指反向变化。转写按规范化文本检查。','']+table(['场景','要求','共同通过','新增','失去','都没通过'])
    for k,ps in cases.items():
        for key,label in [('exact','单次转写一致'),('play','播放合格'),('joint','播放合格且一秒内起声'),('fast','上项且单次转写一致')]:md.append(line(k,label,*pair_stats(ps,key)))
    if not pilot:md+=sensitivity(cases['退化'])
    out.mkdir();(out/'report.md').write_text('\n'.join(md)+'\n');(out/'rows.json').write_text(json.dumps(cases,ensure_ascii=False,indent=1,allow_nan=False))
    for p in out.iterdir():proof[p]=sha(p)
    (out/'checksums.json').write_text(json.dumps({str(p):h for p,h in proof.items()},indent=1));print('\n'.join(md[:32]))
if __name__=='__main__':run(P(sys.argv[1]),sys.argv[2:]==['pilot'])
