"""Re-score all planned turns, including those missing a measurable onset."""
import argparse, csv, hashlib, json, math
from pathlib import Path as P
from collections import defaultdict


def check_file(path, hashes):
    val=hashlib.sha256(path.read_bytes()).hexdigest()
    if val!=hashes[str(path)]:raise ValueError(str(path))
    return val


def measured(row, key):
    t=row[key]
    return type(t) in (int,float) and math.isfinite(t) and t>=0


def qualify(r):
    if not r['strict'] or not r['observed']:return '技术或历史失败'
    if r['failed'] or r['tail'] or r['fault']!='none' or '�' in r['reply']:return '分句或文本异常'
    if not measured(r,'web_max_stall_ms') or not measured(r,'speech_to_sustained_ms'):return '计时未知或提前输出'
    if r['web_max_stall_ms']>300:return '长断流'
    return '符合播放条件'


def read(folder):
    hashes=json.loads((folder.parent/'sha256.json').read_text())
    for key in ['rows.csv','listening.json','experience.json','evidence.json']:
        check_file(folder/key,hashes)
    with (folder/'rows.csv').open(encoding='utf-8-sig') as fp:original=list(csv.DictReader(fp))
    rows=json.loads((folder/'listening.json').read_text());assert len(original)==len(rows)
    expected=json.loads((folder/'experience.json').read_text())['arms']
    grouped=defaultdict(dict);archive={}
    for x,r in zip(original,rows):
        assert (x['label'],x['id'],x['sha256'],x['performance'])==(r['arm'],r['id'],r['sha256'],str(r['strict']))
        p=P(x['source_path'])/'voice.jsonl'
        if p not in archive:archive[p]=(hashlib.sha256(p.read_bytes()).hexdigest(),p.read_text().splitlines())
        digest,lines=archive[p];assert digest==x['source_voice_sha256']
        src=json.loads(lines[int(x['source_line'])-1]);assert src['sha256']==r['sha256'] and src['id']==r['id']
        if x['warmup']=='True':continue
        group=grouped[r['arm']];tag=(r['id'],r['sha256'],r['eos']);assert tag not in group
        why=qualify(r);ms=r['speech_to_sustained_ms'];ok=why=='符合播放条件'
        group[tag]=dict(id=r['id'],sha256=r['sha256'],eos=r['eos'],stage=why,strict=r['strict'],observed=r['observed'],ms=ms,max_gap=r['web_max_stall_ms'],ok=ok,within=[ok and ms<=n for n in (350,1000,1500,2000)],source=p.resolve().as_uri()+'#L'+x['source_line'])
    for arm,group in grouped.items():
        assert len(group)==expected[arm]['main'] and sum(r['strict'] for r in group.values())==expected[arm]['strict']['n']
    return grouped


def main(folders,out):
    assert __debug__
    md=['# 从用户末音到连续播放的联合检查','','以全部计分输入为分母。按技术及历史有效、有持续声、无分句失败或截尾、无替换字符、末音计时有效、单次断流不超过 300 ms 筛选。满足这些条件后再看首声时限，各列累计。缺测和失败保留在分母。未校验回答语义、读音或播放器真实完成。1、1.5 和 2 秒是探索性观察点。','','|场景|版本|计分|技术有效|符合播放条件|≤350 ms|≤1 s|≤1.5 s|≤2 s|','|---|---|---:|---:|---:|---:|---:|---:|---:|'];pairs=[];detail=[];results={}
    for folder in folders:
        name=folder.name;assert name not in results
        groups=read(folder);results[name]={}
        for arm,g in groups.items():
            rr=list(g.values());results[name][arm]=rr
            vals=[len(rr),sum(x['strict'] for x in rr),sum(x['ok'] for x in rr)]+[sum(x['within'][i] for x in rr) for i in range(4)]
            md.append('|['+name+']('+(folder/'voice_report.md').resolve().as_uri()+')|'+arm+'|'+'|'.join(map(str,vals))+'|')
            for r in rr:
                if r['within'][1]:continue
                val=r['stage'] if not r['ok'] else '首声超过 1 秒'
                detail.append(f"|{name}|{arm}|[{r['id']}]({r['source']})|{val}|"+'|'.join('—' if r[k] is None else str(round(r[k])) for k in ['ms','max_gap'])+'|')
        if 'B' in groups and 'C11' in groups:
            a,b=groups['B'],groups['C11'];assert a.keys()==b.keys()
            for i,n in enumerate([350,1000,1500,2000]):
                counts=[0]*4
                for k in a:counts[2*a[k]['within'][i]+b[k]['within'][i]]+=1
                pairs.append(f'|{name}|{n}|'+ '|'.join(map(str,counts[::-1]))+'|')
    md+=['','## 同一输入的变化','','每行按输入 ID、音频摘要、结束方式核对。不同回复仍计入各自版本。相同对话后续轮可能有不同历史。','','|场景|时限 ms|都达标|仅 B|仅 C11|都未达标|','|---|---:|---:|---:|---:|---:|',*pairs,'','## 未达到 1 秒且连续播放的样本','','按先后检查仅列首个原因。时长为毫秒。','','|场景|版本|输入|首项原因|末音到持续声|最长断流|','|---|---|---|---|---:|---:|',*detail]
    out.mkdir(parents=True);(out/'rows.json').write_text(json.dumps(results,ensure_ascii=False,allow_nan=False,indent=1));(out/'report.md').write_text('\n'.join(md)+'\n');print('\n'.join(md[:16]))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('folders',type=P,nargs='+');p.add_argument('--out',required=True,type=P);a=p.parse_args();main(a.folders,a.out)
