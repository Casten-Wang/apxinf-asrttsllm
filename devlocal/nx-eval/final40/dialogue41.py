"""Supplement, never replace, the frozen dialogue score with text-level review."""
import sys, csv, hashlib, json
from pathlib import Path as P
from collections import Counter
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from review31.joint import read

def run(folder,out):
    hashes={'F32':'4372887d967ceacb1fd568aae30328d5ef187624589c9a2a452f4ad1081153f4','B':'01b9e99240bd97eb3f0f5930351422eab7436ea20579ee31edda46dde51c8e6c','C11':'ded3bf25dc3e84db51acce324fbc9ebb57d1d7d3bcba0f9cfff42bb3a4d64e1d'}
    notes={'s1_t10':('明确','清楚地区分过去住北京和现在住上海，关键词要求额外出现“不”。'), 's2_t08':('有歧义','三个版本均答整理笔记，这是用户首次指定的名称。若追溯最初模型生成的计划，名称又不同。'), 's2_t09':('仅确认','没有复述时限，下一轮准确说出两个小时。')}
    c={'s1_t09':('错误','两侧把忌口听成籍口。B 结合历史答出香菜，C11 给出未经用户确认的籍贯，漏掉忌口。'), 's2_t11':('仅确认','没有复述第一、四步内容，下一轮能说出第四步。'), 's2_t13':('错误','第二步沿用旧值，练习口语错放到第三步，漏了复习。'), 's2_t14':('错误','又把第二步说成整理笔记。')}
    checks={'B':{},'C11':c,'F32':{k:c[k] for k in ('s2_t13','s2_t14')}}
    groups=read(folder); table=[];summary=[]
    with (folder/'rows.csv').open(encoding='utf-8-sig') as fp:rows=list(csv.DictReader(fp))
    for arm,h in hashes.items():
        g={r['id']:r for r in groups[arm].values()}; count=Counter(); tags=set()
        for row in rows:
            if row['label']!=arm or row['warmup']=='True':continue
            assert row['source_voice_sha256']==h and row['id'] not in tags
            tag=row['id'];tags.add(tag);r=g[tag];kw=row['alias_pass']=='True'
            status,reason=checks[arm].get(tag,notes.get(tag,('明确','')))
            assert kw or reason
            count[status]+=1;count['关键词']+=kw; count['联合']+=r['ok'] and status=='明确';count['时限']+=r['within'][1] and status=='明确'
            reply=' / '.join(row['reply'].splitlines()).replace('|','／')
            table.append(f"|{arm}|[{tag}]({r['source']})|{'通过' if kw else '未过'}|{status}|{r['stage']}|{reply}|{reason}|")
        assert len(tags)==24 and count['关键词']=={'B':22,'C11':18,'F32':20}[arm]
        summary.append('|'+arm+'|'+ '|'.join(str(count[k]) for k in ['关键词','明确','仅确认','有歧义','错误','联合','时限'])+'|')
    md=['# 多轮回答逐条复核','','每组两段对话各 14 轮，前两轮建历史，余下共 24 轮。保留冻结关键词规则，另由 AI 助手结合原问题和上文逐条复核回复文字。仅确认、有歧义均单列。最后两列额外要求技术与历史有效、未报告截尾等异常、无超过 300 ms 的断流。时限从源语音末音算到持续出声。未评价声学可懂度。','', '|版本|关键词|明确符合|仅确认|有歧义|错误|明确且播放合格|还满足 1 秒|','|---|---:|---:|---:|---:|---:|---:|---:|',*summary,'',f"[排播试听]({(folder/'audio/replay.md').resolve().as_uri()})",'', '|版本|轮次|关键词|文本复核|播放检查|模型回复|复核说明|','|---|---|---|---|---|---|---|',*table]
    with out.open('x') as f:f.write('\n'.join(md)+'\n')
    print(summary)
if __name__=='__main__':run(P('reports/turn41/turns'),P('reports/dialog41/semantics.md'))
