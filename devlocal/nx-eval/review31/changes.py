from pathlib import Path as P
import json,re,hashlib
from urllib.parse import unquote,urlparse

def load(p):return json.loads(p.read_text())

def checked(p,h):
    assert hashlib.sha256(p.read_bytes()).hexdigest()==h[str(p)]
    return p

def make():
    assert __debug__
    root=P('reports/three28');h=load(root/'sha256.json');d=root/'common';m=load(P('reports/joint31/rows.json'))['common']
    items={(x['arm'],x['id']):x for x in load(checked(d/'listening.json',h))};tracks={}
    for line in checked(d/'audio/replay.md',h).read_text().splitlines():
        if '[重建](' not in line:continue
        _,arm,key=line.split('|')[:3];uri=re.search(r'\[重建\]\(([^)]+)\)',line)[1]
        checked(P(unquote(urlparse(uri).path)).relative_to(P.cwd()),h);tracks[arm.strip(),key.strip()]=uri
    md=['# 常规输入逐对复核','','时间为末音校正后的持续首声和最大单次断流，单位 ms。链接音轨从输入末帧开始，另计的源文件尾静音未写入音轨。达标要求首声在一秒内，同时满足[播放条件](%s)。末两列为整轮额外合成尝试次数。算术题中 C11 答错，即使播放达标仍有内容问题。'%P('reports/joint31/report.md').resolve().as_uri(),'','|输入|达标|B 首声 / 断流|C11 首声 / 断流|B 重试|C11 重试|','|---|---|---|---|---:|---:|']
    rows=[]
    for a,b in zip(m['B'],m['C11']):
        assert a['id']==b['id'] and a['sha256']==b['sha256'];key=a['id'];links=[];attempts=[]
        for arm,row in [('B',a),('C11',b)]:
            v=items[arm,key];assert v['sha256']==row['sha256'] and v['speech_to_sustained_ms']==row['ms'] and v['web_max_stall_ms']==row['max_gap']
            links.append('[%.1f / %.1f](%s)'%(row['ms'],row['max_gap'],tracks[arm,key]));attempts.append(v['retries'])
        status=['均未达标','仅 C11','仅 B','均达标'][2*a['within'][1]+b['within'][1]]
        rows.append((status.startswith('仅'), '|'+ '|'.join([key,status,*links,*attempts])+'|'))
    assert len(rows)==25 and sum(pair[0] for pair in rows)==12
    md.extend(text for _,text in sorted(rows,reverse=True));out=P('reports/joint31/changes.md')
    with out.open('x') as f:f.write('\n'.join(md)+'\n')
    print(out,len(rows),'matched inputs,',len(rows)*2,'audio tracks')
if __name__=='__main__':make()
