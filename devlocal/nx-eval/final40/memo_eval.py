"""Separate final-clause hits, unassigned worker requests and user-perceived timing."""
import json,sys,re,hashlib,statistics,collections
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from integration32 import snapshot as s
from integration32.startup import load, check
from review31 import joint

def main(root,out):
    assert __debug__ and not out.exists()
    s.matrix.FIT['M41']='fitM41'
    if not root.exists():s.snapshot(root,dict(turns={'F32':'cycle32','M41':'memo41'}),[],False)
    files={root/'proof.json',P(__file__),P('final40/memo.sh'),P('tts/memo41/edge28.patch'),P('tts/memo41/memo41.py')}
    for f,h in load(root/'proof.json').items():check(P(f),h)
    scores=joint.read(root/'turns');assert scores['M41'].keys()==scores['F32'].keys()
    runs=[P('runs',p+'-turns') for p in ['cycle32','memo41']];sr=[d/'voice.jsonl' for d in runs];log=runs[1]/'tts.log';files.update([log,*sr]);raw=[list(map(json.loads,f.read_text().splitlines())) for f in sr];assert list(map(len,raw))==[28,28]
    logtext=log.read_text()
    work=re.findall(r'\[memo41\] source=(\w+) saved=([01]) trailer_sent=([01]) resident_bytes=(\d+)',logtext)
    assert work and len(work)==logtext.count('[memo41] source=') and all(x[0] in ('hit','miss','bypass') for x in work)
    peak=max(int(w[-1]) for w in work);assert peak<=1048576
    clauses=lambda r:[e for _,e in r['events'] if e['type']=='tts_clause']
    detail=[];counts=collections.Counter();delta=[];deltahit=[];worker=collections.Counter(w[0] for w in work)
    for n,(a,b) in enumerate(zip(*raw),1):
        key=tuple(a[k] for k in ('id','sha256','eos'));assert key==tuple(b[k] for k in ('id','sha256','eos'))
        c,d=clauses(a),clauses(b);hits=0;unknown=0
        for z in d:
            labels=z['memo41_sources'];assert len(labels)==z['attempts'] and set(labels)<={'hit','miss','bypass','unknown'}
            assert z['inference_attempts']==(None if 'unknown' in labels else len(labels)-labels.count('hit'))
            if 'hit' in labels:assert labels==['hit'] and not z['failed'] and not z['tail_cut']
            hits+=labels.count('hit');unknown+=labels.count('unknown');counts.update(labels)
        same=a['reply']==b['reply'] and a['asr']==b['asr'];samec=[x['text'] for x in c]==[x['text'] for x in d];paths=[r/(x['tag']+'.wav') for r,x in zip(runs,[a,b])];files.update(paths)
        pcm=all(f.exists() for f in paths) and paths[0].read_bytes()==paths[1].read_bytes()
        counts['same']+=same;counts['pcm']+=pcm;counts['samec']+=samec
        diff='—';gap='—'
        if key in scores['F32']:
            u,v=[scores[arm][key] for arm in ('F32','M41')];gap=f"{u['max_gap']} / {v['max_gap']}"
            if all(joint.measured(x,'ms') and x['observed'] for x in (u,v)):
                diff=round(v['ms']-u['ms'],2);delta.append(diff)
                if hits:deltahit.append(diff)
        detail.append(f"|[{a['id']}]({sr[1].resolve().as_uri()}#L{n})|{len(d)}|{hits}|{unknown}|{int(same)}|{int(samec)}|{int(pcm)}|{diff}|{gap}|")
    assert counts['hit']<=worker['hit']
    med=lambda a:round(statistics.median(a),1) if a else '—'
    md=['# 同一会话内的 TTS 短句复用','',f"两段各 14 轮，含 4 个建立历史轮。终答分句可识别的尝试中，复用 {counts['hit']}，未命中 {counts['miss']}，跳过 {counts['bypass']}，状态未知 {counts['unknown']}。进程共记 {len(work)} 次请求，命中 {worker['hit']}，包括可能被丢弃的投机请求。已留存帧数据峰值 {peak} 字节，未计 Python 对象。命中只表示重用推理结果。",
        '',f"逐轮比较，识别和答复均同文 {counts['same']}/28，分句文本相同 {counts['samec']}/28，整轮 WAV 逐字节相同 {counts['pcm']}/28。计分轮中可测的 {len(delta)} 轮配对首声中位差 {med(delta)} ms，含命中的 {len(deltahit)} 轮为 {med(deltahit)} ms。差值为 M41 减 F32。命中可能在后续分句。单遍时序包含调度波动，不将变化全归因于复用。",
        '',f"[整机统计]({(root/'index.md').resolve().as_uri()}) · [播放判定]({(root/'joint/report.md').resolve().as_uri()})",'','|轮次|分句|命中|未知|同文|同分句|同 WAV|首声差 ms|最长断流 F32 / M41 ms|','|---|---|---|---|---|---|---|---|---|',*detail]
    out.mkdir();(out/'report.md').write_text('\n'.join(md)+'\n');files.add(out/'report.md');(out/'checksums.json').write_text(json.dumps({str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(files) if f.exists()},indent=1));print(md[2],md[4])
if __name__=='__main__':main(*map(P,sys.argv[1:]))
