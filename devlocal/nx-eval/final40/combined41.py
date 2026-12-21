"""Union the 12 degraded cases from hard with 87 extra, keeping their original scores."""
from pathlib import Path as P
import sys,json,hashlib,re,collections
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
import voice_report
from integration32.recognition35 import tally,load,check

def report(hard,extra,out):
    assert __debug__ and not out.exists()
    files={P(__file__),P('catalog.json'),P('voice_report.py'),P('integration32/recognition35.py')}
    catalog={r['id']:r for r in load(P('catalog.json'))};plans,_=voice_report.selections(catalog)
    ids=plans['degraded'];assert len(ids)==len(set(ids))==99 and set(voice_report.MIX)==set(ids)&set(plans['hard'])
    byhash=collections.defaultdict(list);groups=collections.defaultdict(list);results={};table=[]
    for i in ids:
        c=catalog[i];byhash[c['sha256']].append(i);groups[c['category']].append(i)
        if c['category']=='noise':groups['s'+re.search(r'_s(\d+)_',i)[1]].append(i)
    assert len(byhash)==94 and len({catalog[i]['ref'] for i in ids})==10
    for folder,scene,want in [(hard,'hard',voice_report.MIX),(extra,'extra',plans['extra'])]:
        chk=folder/'checksums.json';files.add(chk)
        for p,h in load(chk).items():check(P(p),h)
        src=folder/'rows.json';assert str(src) in load(chk)
        for arm in ('B','F32'):
            sub=[r for r in load(src) if r['scenario']==scene and r['arm']==arm and r['id'] in ids]
            assert len(sub)==len(want) and {r['id'] for r in sub}==set(want)
            for r in sub:
                i=r['id'];assert (arm,i) not in results and r['sha256']==catalog[i]['sha256'] and r['ref']==catalog[i]['ref']
                results[arm,i]=r
    for i in ids:assert results['B',i]['eos']==results['F32',i]['eos']
    names={'clean_control':'原声对照','noise':'加噪','s20':'其中 20 dB','s10':'其中 10 dB','s05':'其中 5 dB','s00':'其中 0 dB','mic_extremes':'音量与频响等','reverb_echo':'混响与回声','frame_loss_gaps':'缺帧与停顿等','format_rate_channel':'格式转换后'}
    assert names.keys()==groups.keys()
    for title,keys in [('全部编号',ids),('去重波形',[v[0] for v in byhash.values()])]+[(name,groups[k]) for k,name in names.items()]:
        for arm in ('B','F32'):
            table.append('|'+ '|'.join(map(str,[title,arm,*tally([results[arm,k] for k in keys])]))+'|')
    md=['# 中文退化语音全集','','将困难组的 12 条与扩展组的 87 条按编号、波形摘要、结束方式核对。10 种参考文本，94 种输入波形。按目录顺序每种摘要保留第一条作去重敏感性检查。子组按原始编号统计。每次都按 16 kHz 单声道及 16 ms 步长发送。格式和节奏名称只表示语料来源，不能证明线上变采样率、乱序或网络抖动下的表现。','','字错率计入无转写。交集为一次转写且归一文本完全一致、播放合格。末列再要求从末音到持续出声不超过一秒。未校验回答是否正确。','','|输入|版本|计数|无转写|多次|错字 / 总字数|一致|播放合格|交集|交集且 ≤1 s|','|---|---|---|---|---|---|---|---|---|---|',*table,'','## 同波形用例','']
    md += ['- '+'、'.join(g) for g in byhash.values() if len(g)>1]
    md+=['','## 逐条配对','','|输入|参考|B 识别|F32 识别|B / F32 播放通过|','|---|---|---|---|---|']
    for i in ids:
        a,b=[results[x,i] for x in ('B','F32')];link=lambda r:'['+(' / '.join(r['asr']) or '无转写').replace('|','／')+']('+r['source']+')'
        md.append(f"|{i}|{a['ref']}|{link(a)}|{link(b)}|{int(a['play'])} / {int(b['play'])}|")
    out.mkdir();(out/'report.md').write_text('\n'.join(md)+'\n');files.add(out/'report.md');(out/'checksums.json').write_text(json.dumps({str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(files)},indent=1));print(*table,sep='\n')
if __name__=='__main__':report(*map(P,sys.argv[1:]))
