"""Check complete 10 ms windows and attribute latency and quality on paired TTS data."""
from pathlib import Path as P
import numpy as np,sys,json,hashlib,math,statistics as st
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from playout import schedule
from direct18 import dist,pair
files={P(__file__),P('playout.py'),P('direct18.py')}
def sha(p):
    files.add(p);return hashlib.sha256(p.read_bytes()).hexdigest()
def load(p):
    files.add(p);return json.loads(p.read_bytes())

def verify(r,source):
    pcm=P(r['pcm']);assert sha(pcm)==source['sha256']==r['sha256']
    x=np.fromfile(pcm,'<i2');assert len(x)==sum(source['packet_samples'])==source['samples']
    spans,gaps,end=schedule([(t,1,n*2) for t,n in zip(source['arrivals_ms'],source['packet_samples'])])
    assert abs(end-r['web_end_ms'])<.001
    h=np.flatnonzero(np.mean((x[:len(x)//240*240].reshape(-1,240).astype(float)/32768)**2,axis=1)>.01**2).tolist()
    def clock(i):return next(t+(i*240-a)/24 for a,b,t in spans if a<=i*240<b)
    start=next((clock(i) for i,k in zip(h,h[2:]) if k-i<=4 and not any(i*240<pos<(k+1)*240 for pos,_ in gaps)),None)
    old=r.get('web_sustained_ms');changed=((start is None)!=(old is None)) or (start is not None and abs(start-old)>.001)
    holes=[dt for pos,dt in gaps if h and h[0]*240<pos<(h[-1]+1)*240]
    ok=bool(r['eligible'] and start is not None);exact=r['spoken_score'] is not None and not r['spoken_score']['edits']
    return dict(id=r['key'],text=r['text'],sha=r['sha256'],old=old,onset=start,changed=changed,max_gap=max(holes,default=0),
      total=r['total_ms'],audio=r['audio_ms'],eligible=ok,exact=exact,fast=ok and start<=1000 and max(holes,default=0)<=300,
      retries=r.get('retries'),heard=r['heard'],known=r.get('meta_known',True),peak=int(np.max(abs(x.astype(int)),initial=0)),
      clip=r['clip_fraction'],speech_ms=len(h)*10)

def main(out):
    assert __debug__ and not out.exists()
    direct=P('reports/direct42');clause=P('reports/clause33')
    d=load(direct/'details.json')['groups'];c=load(clause/'audit.json')
    for manifest in [load(direct/'checksums.json'),c['sha256'],load(P('reports/retry42/checksums.json'))]:
        for p,h in manifest.items():assert sha(P(p))==h,p
    table={};md=['# 合成首声、完整性及逐句变化','',
    '每组 48 句。重算每包排播时钟。首声要求 50 ms 内至少三个完整的 10 ms 活动窗，首窗至第三窗结束不得跨断流。断流计算延伸到最后活动窗结束。已校验音频哈希与到包记录。','',
    '可用句按对应直连或网关审计过滤，并要求有完整持续声。A 网关缺少完成标志，可用只表示没看到异常。下表的时延、最长断流超过 300 ms 的句数、加权 RTF 仅统计可用句。最后三列以所有计划句为分母。限时合格还要求持续出声不超过一秒且无长断流。读法一致只代表按预设发音回读零编辑，未知不计为一致。','',
    '|路径|版本|可用|首声 P50 / P95 ms|总耗时 P50 / P95 ms|长断流|加权 RTF|限时合格|回读一致|两项都过|',
    '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for path in ['直连','网关']:
        for arm in ['A','B','F32']:
            rows=d[arm]['rows'] if path=='直连' else [r for r in c['rows'] if r['run']==('clause33F32' if arm=='F32' else 'clause09'+arm)]
            raw=load(P('runs',rows[0]['run'],'results.json'))['rows'];assert len(rows)==len(raw)==48 and [r['key'] for r in rows]==[r['key'] for r in raw]
            z=table[path+arm]=[verify(r,u) for r,u in zip(rows,raw)];ok=[r for r in z if r['eligible']]
            rtf=sum(r['total'] for r in ok)/sum(r['audio'] for r in ok)
            md.append('|'+ '|'.join(map(str,[path,arm,len(ok),pair(dist(r['onset'] for r in ok)),pair(dist(r['total'] for r in ok)),sum(r['max_gap']>300 for r in ok),round(rtf,5),sum(r['fast'] for r in z),sum(r['exact'] for r in z),sum(r['exact'] and r['fast'] for r in z)]))+'|')
    md+=['','## 网关逐句配对','', '按两端均可用的句子计算各项的逐句差中位数，单位 ms。后两列在全部输入上统计。','',
      '|后者减前者|两端可用|首声差|总耗时差|首声更快|新增限时合格|失去限时合格|','|---|---:|---:|---:|---:|---:|---:|']
    for arm in ['A','B']:
        pairs=list(zip(table['网关'+arm],table['网关F32']));assert all(a['id']==b['id'] and a['text']==b['text'] for a,b in pairs)
        ok=[(a,b) for a,b in pairs if a['eligible'] and b['eligible']]
        diff=lambda k:round(st.median(b[k]-a[k] for a,b in ok),2)
        md.append('|'+ '|'.join(map(str,[arm+' → F32',len(ok),diff('onset'),diff('total'),sum(b['onset']<a['onset'] for a,b in ok),sum(not a['fast'] and b['fast'] for a,b in pairs),sum(a['fast'] and not b['fast'] for a,b in pairs)]))+'|')
    md+=['','## F32 网关的首次合成与重试','', '|分组|条数|首声 P50 / P95 ms|额外尝试|限时合格|回读一致|','|---|---:|---:|---:|---:|---:|']
    for retry in (False,True):
        z=[r for r in table['网关F32'] if bool(r['retries'])==retry];md.append('|'+ '|'.join(map(str,['重试' if retry else '首试',len(z),pair(dist(r['onset'] for r in z)),sum(r['retries'] for r in z),sum(r['fast'] for r in z),sum(r['exact'] for r in z)]))+'|')
    changes=[(k,r['id'],r['old'],r['onset']) for k,v in table.items() for r in v if r['changed']]
    md+=['',f'检查 {sum(map(len,table.values()))} 份输出，修正完整窗后 {len(changes)} 份首声变化。','']+[str(t) for t in changes]
    md+=['','## F32 网关回读差异','', '同音、繁简、数字及外语转写差异需要结合音频复核。','', '|样本|文本|回读|重试数|首声 ms|','|---|---|---|---:|---:|']
    for r in table['网关F32']:
        if not r['exact']:md.append(f"|{r['id']}|{r['text']}|{r['heard']}|{r['retries']}|{r['onset']:.1f}|")
    out.mkdir();(out/'report.md').write_text('\n'.join(md)+'\n');(out/'rows.json').write_text(json.dumps(table,ensure_ascii=False,allow_nan=False,indent=1));files.update(out.iterdir());(out/'checksums.json').write_text(json.dumps({str(p):sha(p) for p in sorted(files)},indent=1));print(*md[8:31],sep='\n')
if __name__=='__main__':main(P(sys.argv[1]))
