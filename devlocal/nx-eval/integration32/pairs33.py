"""Supplement verified snapshots with last-speech pairing and denominator changes."""
import sys, json, hashlib, argparse, math, statistics
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from review31 import joint
from integration32.startup import load,check

def q(vals):
    v=sorted(vals)
    return [round(statistics.median(v),1),round(v[math.ceil(.95*len(v))-1],1)] if v else [None,None]

def show(v):return ' / '.join('—' if n is None else str(n) for n in v)

def main(root,out,target):
    assert __debug__ and not out.exists() and target!='B' and target.isalnum()
    proof=root/'proof.json';files={proof,P(__file__),P(joint.__file__)}
    for f,h in load(proof).items():check(P(f),h)
    results={};notes=[];headers=[]
    for name,arms in load(root/'plan.json')['scenarios'].items():
        if not {'B',target}<=set(arms) or name in ('recovery','barge','wire'):continue
        d=root/name;g=joint.read(d);a,b=g['B'],g[target];assert a.keys()==b.keys()
        raw={(x['arm'],x['id'],x['sha256'],x['eos']):x for x in load(d/'listening.json')}
        rows=[]
        for k,x in a.items():
            y=b[k];s,t=(raw[(arm,*k)] for arm in ('B',target))
            usable=all(r['strict'] and r['observed'] and joint.measured(r,'ms') for r in (x,y))
            same=usable and s['asr']==t['asr'] and s['reply']==t['reply'] and s['path']==t['path']=='model'
            rows.append(dict(B=x,candidate=y,comparable=usable,same_model_text=same,delta=round(y['ms']-x['ms'],4) if usable else None,paths=[s['path'],t['path']]))
        pairs=[r['delta'] for r in rows if r['comparable']];same=[r['delta'] for r in rows if r['same_model_text']]
        headers.append(f'|{name}|{len(rows)}|{len(pairs)}|{show(q(pairs))}|{len(same)}|{show(q(same))}|')
        changes={}
        for n in (None,350,1000,1500,2000):
            cells=[[],[],[],[]]
            def qualifies(r):return r['ok'] and (n is None or r['ms']<=n)
            for r in rows:
                x,y=r['B'],r['candidate'];i=2*qualifies(x)+qualifies(y);cells[i].append(x['id'])
            changes[str(n)]=dict(neither=cells[0],gain=cells[1],loss=cells[2],both=cells[3]);assert sum(map(len,cells))==len(rows)
            notes.append('|'+name+'|'+str(n or '不限')+'|'+'|'.join(str(len(c)) for c in cells[::-1])+'|')
        results[name]=dict(rows=rows,changes=changes,paired=q(pairs),same_model=q(same))
    assert results
    md=['# B 与 '+target+' 的同输入配对','', '按输入编号、音频摘要和结束方式逐一对应，排除建历史轮。差值为 '+target+' 减 B，从末个活动窗到模拟网页持续出声。若两版均技术有效且可测，进入时间差统计。同文额外要求相同识别、相同回复且两边均走模型。对话历史仍可不同。小样本 P95 常取最大值。','', '|场景|全部|可配对|逐对差 P50 / P95 ms|同文|同文逐对差 P50 / P95 ms|','|---|---:|---:|---:|---:|---:|',*headers,'','## 连续播放与首声等待','', '全部计分轮进入分母，失败与不可测保留。播放条件另见[联合检查]('+(root/'joint/report.md').resolve().as_uri()+')。未评判回答内容或发音。','', '|场景|限时 ms|都符合|仅 B|仅 '+target+'|都未符合|','|---|---:|---:|---:|---:|---:|',*notes]
    out.mkdir();(out/'report.md').write_text('\n'.join(md)+'\n');(out/'details.json').write_text(json.dumps(results,ensure_ascii=False,indent=1,allow_nan=False));files.update(out.iterdir());(out/'checksums.json').write_text(json.dumps({str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(files)},indent=1));print(*headers,sep='\n')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=P);p.add_argument('out',type=P);p.add_argument('target');a=p.parse_args();main(a.root,a.out,a.target)
