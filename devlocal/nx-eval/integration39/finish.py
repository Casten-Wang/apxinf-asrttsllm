# coding: utf-8
"""Validate the client playout clock separately from model and endpoint clocks."""
import csv,json,hashlib,sys,statistics,math
from pathlib import Path as P
from collections import defaultdict
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from review31 import joint
from integration32.startup import check,load
from integration32.pairs33 import q,show
from playout import calculate

def report(root,out):
    assert __debug__ and not out.exists()
    files={P(__file__),P('playout.py'),P(joint.__file__),root/'proof.json'}
    for f,h in load(root/'proof.json').items():check(P(f),h)
    data=[];summary=[];details=[];top=[];archive={}
    for name in load(root/'joint/rows.json'):
        folder=root/name;groups=joint.read(folder);per=defaultdict(list)
        with (folder/'rows.csv').open(encoding='utf-8-sig') as f:src=list(csv.DictReader(f))
        audio=load(folder/'listening.json');assert len(audio)==len(src)
        for row,r in zip(src,audio):
            if row['warmup']=='True':continue
            arm=r['arm'];key=(r['id'],r['sha256'],r['eos']);x=groups[arm][key]
            d=P(row['source_path']);p=d/'voice.jsonl';files.add(p)
            if p not in archive:archive[p]=list(map(json.loads,p.read_text().splitlines()))
            v=archive[p][int(row['source_line'])-1];assert v['id']==key[0]
            t=dict(scenario=name,arm=arm,**x,route=r['path'],reply=r['reply'],asr=r['asr'],end=None,last=None)
            if x['observed']:
                files.add(d/(v['tag']+'.wav'));a=calculate(d,v)
                assert a['pcm_sha256']==row['pcm_sha256']
                for k in ['web_end_ms','web_last_ms','web_max_stall_ms','web_underrun_ms','web_all_stall_ms']:
                    assert abs(a[k]-float(row[k]))<.001
                pcm=sum(b[2] for b in v['timeline'])/48
                assert abs(a['web_end_ms']-v['timeline'][0][0]-20-pcm-a['web_all_stall_ms'])<.001
                t.update(samples_ms=pcm,stalls=a['web_underrun_ms'],long=a['web_stalls_300'],span=a['web_last_ms']-a['web_voice_ms'],chars=int(row['reply_chars']),retry=int(row['retries']))
                if row['tail_status']=='ok':
                    tail=float(row['tail_ms']);t.update(end=tail+a['web_end_ms'],last=tail+a['web_last_ms'])
                    if x['ms'] is not None:assert abs(tail+a['web_sustained_ms']-x['ms'])<.001
            data.append(t);per[arm].append(t)
        for arm,allrows in per.items():
            assert len(allrows)==len(groups[arm]);obs=[t for t in allrows if t['observed']];valid=[t for t in obs if t['end'] is not None]
            for route in ['全部','model','local']:
                g=[t for t in valid if route=='全部' or t['route']==route]
                if not g and route!='全部':continue
                def stat(k):return show(q(t[k] for t in g if t[k] is not None))
                def total(k):return sum(t[k] for t in g)
                pct=round(100*total('stalls')/total('span'),2) if total('span') else '—'
                entry=[name,arm,route,len(g),stat('ms'),stat('last'),stat('end'),stat('chars'),stat('samples_ms'),total('retry'),total('long'),round(total('stalls')),pct]
                details.append('|'+'|'.join(map(str,entry))+'|')
                if route=='全部':
                    summary.append([name,arm,len(allrows),len(obs),len(g),sum(t['ok'] for t in g),sum(t['within'][1] for t in g),*entry[4:]])
                    for t in sorted(g,key=lambda t:-t['stalls'])[:3]:
                        top.append(f"|{name}|{arm}|[{t['id']}]({t['source']})|{t['route']}|{t['stage']}|{round(t['end'])}|{round(t['stalls'])}|{round(t['max_gap'])}|{t['retry']}|")
    md=['# 整轮播放结束与断流占比','','按收到的 PCM 包重新排播，校验波形摘要与播放时长。首包时刻加 20 ms、全部 PCM 时长和全部供给中断，应等于播放结束时刻。首声、末声、播完均从用户最后一个活动窗计，播完包含回复尾静音。回复缩短、漏读或截尾也可能缩短播完时间。',
        '', '计划使用全部计分输入，可测要求可观测且有源末音标注。漏答、跨轮等可能无可测波形。同一音频在不同协议下单列。联合标准见[播放筛查]('+(root/'joint/report.md').resolve().as_uri()+')。数值为中位数 / P95，时间为 ms。',
        '', '|场景|版本|计划|可观测|可测|符合播放|再限 1 秒|首声|末声|播完|回复字数|PCM 时长|重试数|长断流次数|断流总时长|占比 %|', '|'+'---|'*16,*['|'+'|'.join(map(str,row))+'|' for row in summary],
        '', '## 按回复来源拆分','','model 表示语言模型，local 表示本地规则。断流只计首个和末个活跃窗之间的供给中断，长断流为单次超过 300 ms。占比是总断流除以总活跃跨度，跨度包含自然停顿。',
        '', '|场景|版本|来源|可测|首声|末声|播完|回复字数|PCM 时长|重试数|长断流次数|断流总时长|占比 %|','|'+'---|'*13,*details,
        '', '## 每组累计断流最长的三轮','','|场景|版本|输入|来源|播放筛查|播完|断流总时长|最长单次|重试|','|'+'---|'*9,*top]
    out.mkdir();(out/'report.md').write_text('\n'.join(md)+'\n');(out/'rows.json').write_text(json.dumps(data,indent=1,ensure_ascii=False,allow_nan=False))
    files.update(out.iterdir());(out/'checksums.json').write_text(json.dumps({str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(files)},indent=1));print(*md[8:8+len(summary)],sep='\n')
if __name__=='__main__':report(*map(P,sys.argv[1:]))
