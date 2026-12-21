"""Within-input dispersion from the warmed repeated measures, without pooling trials."""
import hashlib,json,sys,math
from pathlib import Path as P
from collections import defaultdict
from statistics import median
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from review31 import joint
from integration32.startup import load,check
from voice_report import REPEAT,REPS

def spread(values):
    if not values:return '—'
    return f'{median(values):.1f} ({min(values):.1f}–{max(values):.1f})'

def analyze(root,out):
    proof=root/'proof.json';assert __debug__ and not out.exists()
    files={proof,P(__file__),P(joint.__file__),P('voice_report.py')}
    for f,h in load(proof).items():check(P(f),h)
    assert set(load(root/'plan.json')['scenarios'])==set(REPS) and len(REPS)==3
    records=defaultdict(list);details=[];summary=[]
    for i,scene in enumerate(REPS,1):
        folder=root/scene; groups=joint.read(folder);assert set(groups)=={'B','F32'}
        assert groups['B'].keys()==groups['F32'].keys() and sorted(k[0] for k in groups['B'])==sorted(REPEAT)
        for arm,prefix in [('B','repeat32B'),('F32','repeat32F')]:
            run=P('runs',prefix+'-'+scene);inv=run/'invocation.json';files.add(inv)
            assert load(inv)['commands']==['paced14/voice.py '+' '.join(REPEAT)] and load(inv)['arm']==arm
            assert [json.loads(s)['id'] for s in (run/'voice.jsonl').read_text().splitlines()]==REPEAT
            assert all(v['source'].split('#')[0]==(run/'voice.jsonl').resolve().as_uri() for v in groups[arm].values())
        for raw in load(folder/'listening.json'):
            arm=raw['arm']; r=groups[arm][raw['id'],raw['sha256'],raw['eos']]
            records[r['id'],arm].append(dict(r,trial=i,asr=raw['asr'],route=raw['path'],reply=raw['reply'],pcm=raw['pcm_sha256']))
    for tag in REPEAT:
        assert len({r['sha256'] for arm in ('B','F32') for r in records[tag,arm]})==1
        for arm in ('B','F32'):
            rows=records[tag,arm];assert [r['trial'] for r in rows]==[1,2,3]
            audible=[r for r in rows if r['observed'] and joint.measured(r,'ms')]
            unique=[len({json.dumps(r[k],sort_keys=True) for r in audible if r[k]}) for k in ('asr','reply','pcm')]
            times=[r['ms'] for r in audible];gaps=[r['max_gap'] for r in audible if joint.measured(r,'max_gap')]
            summary.append(f"|{tag}|{arm}|{len(times)}/3|{' / '.join(map(str,unique))}|{spread(times)}|{spread(gaps)}|{sum(r['ok'] for r in rows)}|{sum(r['within'][0] for r in rows)}|{sum(r['within'][1] for r in rows)}|")
            for r in rows:
                text=r['reply'].replace('|','／').replace('\n',' ')[:60]
                details.append(f"|[{tag}]({r['source']})|{arm}|{r['trial']}|{r['route']}|{r['stage']}|{r['ms']}|{text}|")
    report=['# 五条输入各复测三遍','','同一输入按编号和音频摘要复核。每批重新启动三模型，按相同顺序测试五条，批次间交替先测的版本。各条独立列出三个观测的中位数与范围，单位毫秒。可测指可重建末音到持续声。种类统计只算可测行的非空值。播放及限时列均以三遍为分母。重复采样不增加独立说话人数量。','','|输入|版本|可测|转写 / 回复 / 波形种类|首声|最长断流|播放合格|其中 ≤350|其中 ≤1000|','|---|---|---|---|---|---|---|---|---|',*summary,'','|原始行|版本|遍次|路径|播放|首声|回复前 60 字|','|---|---|---|---|---|---|---|',*details]
    out.mkdir();(out/'report.md').write_text('\n'.join(report)+'\n');(out/'items.json').write_text(json.dumps(list(records.values()),ensure_ascii=False,indent=1,allow_nan=False))
    files.update(out.iterdir());(out/'checksums.json').write_text(json.dumps({str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(files)},indent=1));print(*summary,sep='\n')
if __name__=='__main__':analyze(*map(P,sys.argv[1:]))
