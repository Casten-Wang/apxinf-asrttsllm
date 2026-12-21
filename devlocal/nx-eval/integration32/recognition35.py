"""Join validated playout with transcription accuracy, preserving missing requests."""
import csv,json,hashlib,sys
from pathlib import Path as P
from collections import defaultdict
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from readback.score import norm,distance
from review31 import joint
from integration32.startup import load,check

def tally(rows):
    def n(key):return sum(r[key] for r in rows)
    return [len(rows),n('absent'),n('multiple'),f"{n('edits')}/{n('chars')} ({n('edits')*100/n('chars'):.2f}%)",n('exact'),n('play'),n('both'),n('fast')]

def main(root,out):
    assert __debug__ and not out.exists()
    proof=root/'proof.json'
    for f,h in load(proof).items():check(P(f),h)
    allrows=[];totals=[];details=[]
    for name,arms in load(root/'plan.json')['scenarios'].items():
        if name in ('barge','recovery','wire'):continue
        folder=root/name; indexed=joint.read(folder);groups=defaultdict(list)
        with (folder/'rows.csv').open(encoding='utf-8-sig') as f: rows=list(csv.DictReader(f))
        for x in rows:
            if x['warmup']=='True':continue
            arm=x['label'];k=(x['id'],x['sha256'],json.loads(x['eos'].lower()));r=indexed[arm][k]
            transcripts=json.loads(x['asr']); ref=norm(x['ref']); hyp=norm(''.join(transcripts))
            assert ref and len(ref)==int(x['asr_chars']) and distance(ref,hyp)==int(x['asr_edits'])
            exact=len(transcripts)==1 and ref==hyp
            row=dict(scenario=name,arm=arm,id=k[0],sha256=k[1],eos=k[2],condition=x['condition'] or 'degraded',ref=x['ref'],asr=transcripts,absent=not hyp,multiple=len(transcripts)>1,edits=distance(ref,hyp),chars=len(ref),exact=exact,play=r['ok'],both=exact and r['ok'],fast=exact and r['within'][1],source=r['source'])
            groups[arm,'全部'].append(row);allrows.append(row)
            if name=='hard':groups[arm,row['condition']].append(row)
            if not exact:details.append(f"|{name}|{arm}|[{k[0]}]({r['source']})|{row['ref']}|{' / '.join(transcripts) or '无转写'}|{r['stage']}|")
        for arm in arms:
            assert len(groups[arm,'全部'])==len(indexed[arm])
            assert set(indexed[arm])==set(next(iter(indexed.values())))
        for (arm,group),data in sorted(groups.items(),key=lambda t:(t[0][1]!='全部',t[0][1],t[0][0])):
            line='|'+'|'.join(map(str,[name,group,arm,*tally(data)]))+'|';totals.append(line);print(line)
    assert allrows
    md=['# 听清输入和连续播出的交集','','只计非预热轮。按 NFKC 归一，忽略标点、空白和大小写。CER 用全部参考字数作分母，缺失按整句删除，多次转写拼接计错。完全一致另要求只有一次转写。播放筛查按[原口径]('+(root/'joint/report.md').resolve().as_uri()+')执行。交集要求转写完全一致且播放通过，末列再要求末音到持续出声不超过 1 秒。对话回复仍可能答错。多轮包含代词指代，近音、人名、数字写法可能造成字面扣分。','','|场景|条件|版本|计划|无转写|多次|错误字数 / 总字数及 CER|完全一致|播放通过|交集|交集且 ≤1s|','|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|',*totals,'','## 全部不一致项','','|场景|版本|源记录|参考|识别|播放检查|','|---|---|---|---|---|---|',*details]
    out.mkdir();(out/'report.md').write_text('\n'.join(md)+'\n');(out/'rows.json').write_text(json.dumps(allrows,ensure_ascii=False,indent=1))
    files=[P(__file__),P('readback/score.py'),P(joint.__file__),proof,*out.iterdir()]
    (out/'checksums.json').write_text(json.dumps({str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in files},indent=1))
if __name__=='__main__':main(*map(P,sys.argv[1:]))
