"""Join already-reviewed text, measured playout and independently decoded reply PCM by exact source."""
import json,sys,re
from pathlib import Path as P
from urllib.parse import urlsplit,unquote
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from final47.clock import Evidence,sha
from final48.join import line,table
from final47.degraded import NEG
from integration32.recognition35 import norm
from readback import readback as rb


def pinned(ev,p):
    manifest=ev.read(p.parent/'checksums.json')
    ev.add(p,manifest[str(p)])
    return ev.read(p)


def labels(ev):
    tags={}
    for r in pinned(ev,P('final47/semantic/rows.json')):
        tags['common',r['arm'],r['id']]=(r['source'],r['reply'],r['substantive'])
    path=P('reports/dialog41/semantics.md');ev.add(path)
    for text in path.read_text().splitlines():
        if not text.startswith(('|B|[s','|F32|[s')):continue
        _,arm,ref,_,label,_,reply,*_=text.split('|')
        key,url=re.fullmatch(r'\[(s\d_t\d+)\]\((.+)\)',ref).groups()
        tags['turns',arm,key]=(url,reply,label=='明确')
    assert len(tags)==98
    return tags


def compute(ev,root,scenes,arms):
    ev.validate(root)
    timing=pinned(ev,root.with_name(root.name+'Clock')/'rows.json')
    reviews=labels(ev);result=[]
    for scene in scenes:
        path=root/scene/'readback_proof.json'
        proof=ev.read(ev.covered_path(path));data={x['source']:x for x in proof['rows']}
        for name,h in proof['sha256'].items():ev.add(name,h)
        assert len(data)==len(proof['rows'])
        left={}
        for t in timing:
            if t['scene']!=scene or t['arm'] not in arms or t['warmup']:continue
            src=t['source'];arm=t['arm'];key=t['id'];x=data[src]
            u=urlsplit(src);f=P(unquote(u.path));ev.add(f,t['source_voice_sha256'])
            v=ev.lines(f)[int(u.fragment[1:])-1]
            assert v['id']==key==x['id'] and v['sha256']==t['sha256']==x['sha256'] and x['label']==arm
            if key in left:assert left[key]==(v['sha256'],v['eos'])
            left[key]=v['sha256'],v['eos']
            assert x['status'] in ('verified','failed'),(src,x['status'])
            meaning=None
            if scene in ('common','turns'):
                url,reply,meaning=reviews[scene,arm,key]
                formatted=v['reply'].replace('\n',' / ') if scene=='turns' else v['reply']
                assert (url,reply)==(src,formatted),(url,reply,src,v['reply'])
            score=None;heard=None
            if x['scored'] and not {'non_eos','check_asr_provenance','empty_chunk'}.intersection(x['risks']):
                assert x['status']=='verified' and x['pcm_sha256']==t['pcm_sha256'] and x['pcm_sha256']
                assert x['reply']==v['reply'] and t['heard']
                heard=x['heard'];score=rb.score(x['reply'],heard);assert score==x['reply_score']
            ok=bool(score and not score['edits']);play=t['reference'];prompt=len(v['asr'])==1 and norm(v['asr'][0])==norm(v['ref'])
            result.append(dict(scene=scene,arm=arm,id=key,source=src,wav=x.get('wav'),input_exact=prompt,reply=v['reply'],heard=heard,score=score,semantic=meaning,play=play,read_exact=ok,risks=x['risks'],excluded=x['excluded'],readback=x['readback']))
        for arm in arms:
            keys=[r['id'] for r in result if r['scene']==scene and r['arm']==arm]
            assert set(keys)==left.keys() and len(keys)==len(left)>0
    return result


def analyze(root,out,pilot=False):
    assert __debug__ and not out.exists()
    ev=Evidence();ev.add(P(__file__));ev.add(P(rb.__file__));ev.add(P('final47/degraded.py'));ev.add(P('integration32/recognition35.py'))
    rows=compute(ev,root,['common','turns','hard'],['B'] if pilot else ['B','F32'])
    if not pilot:rows+=compute(ev,P('reports/wide41'),['extra'],['B','F32'])
    md=['# 同一轮里听清、答对和播出的交集','','按客户端原始 WAV 的 PCM 哈希、回读切片和输入来源校验。回读要求单轮可比、各块正常结束且有文字。比对整段回复文字，移除标点并统一大小写，不把阿拉伯数字换成读法。字错率只在有可比回读的回复上计算，其他通过数以全部计划计分轮为分母。连续缺字指回读中连续删除至少四字。漏读、同音字和回读识别错误均可能造成差异。回读相符也不能证明自然度。','','限时指用户参考末音后一秒内持续出声且播放合格。语义列引用已复核的常规实质回应和多轮明确符合。困难与附加输入只核文字，不推测语义。附加输入内含一条单独的助手录音，单列排除。','']
    if pilot:md+=['仅用 B 查验计分逻辑。','']
    md+=table(['场景','版本','计划','可比','回读一致','回读编辑 / 字数','连续缺字','限时且回读一致','再限输入一致','限时、回读一致且语义通过'])
    cases=[]
    for scene,arm in dict.fromkeys((r['scene'],r['arm']) for r in rows):
        group=[r for r in rows if (r['scene'],r['arm'])==(scene,arm)]
        if scene=='extra':
            group=[r for r in group if r['id']!=NEG]
        assert len(group)==dict(common=25,turns=24,hard=44,extra=86)[scene]
        scores=[r['score'] for r in group if r['score']];fast=[r for r in group if r['read_exact'] and r['play']['joint1000']]
        count=lambda k:sum(s[k] for s in scores)
        md.append(line(scene,arm,len(group),len(scores),sum(r['read_exact'] for r in group),f"{count('edits')} / {count('ref_chars')}",sum(bool(s['dropped_spans']) for s in scores),len(fast),sum(r['input_exact'] for r in fast),sum(r['semantic'] for r in fast) if scene in ('common','turns') else '—'))
        for r in group:
            s=r['score']
            if not s or not s['edits']:continue
            lost='、'.join(v['text'] for v in s['dropped_spans']) or '—'
            safe=lambda text:text.replace('|','／').replace('\n',' ')
            cases.append(line(scene,arm,f"[{r['id']}]({r['source']})",s['edits'],lost,f"[原声]({r['wav']})",safe(r['reply']),safe(r['heard'])))
    print(*md[-7:],sep='\n')
    md+=['','## 有文字差异的全部可比回复','']+table(['场景','版本','原记录','编辑','连续缺字','音频','答复文字','回读'])+cases
    out.mkdir();(out/'report.md').write_text('\n'.join(md)+'\n');(out/'rows.json').write_text(json.dumps(rows,ensure_ascii=False,allow_nan=False,indent=1))
    for f in out.iterdir():ev.add(f)
    for name,h in ev.hashes.items():assert sha(P(name).read_bytes())==h,name
    (out/'checksums.json').write_text(json.dumps(ev.hashes,indent=1))

if __name__=='__main__':
    assert sys.argv[1:] in (['pilot'],['full'])
    if sys.argv[1]=='pilot':analyze(P('reports/heard52Pilot'),P('reports/read52Pilot'),True)
    else:analyze(P('reports/system50'),P('reports/read52'))
