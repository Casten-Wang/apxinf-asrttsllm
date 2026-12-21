"""Replay archived text through the Release10 splitter, never through a live model.

python3 -B tts/cap_review/replay_second.py --release --out second.json
python3 -B tts/cap_review/replay_second.py fitFlow09 fitF10 --out second_more.json
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch
import flow_audit as audit

ROOT=audit.ROOT;HERE=audit.HERE;APP=ROOT/'apps/Release10'
os.chdir(ROOT)
import test_numeric

KEY='CLAUSE_EARLY_SECOND'
PATCH=HERE/'second.patch'
ORIGINAL='b765ca699d96bb37bcae36bbdd1ba6f596ad283e60a9adc1f6c9b17196800d7e'
GATEWAY='480248aaf0332fa271325f691806f5fce157f48790a52979387a8193a60932ad'


def prepare(tmp):
    app=tmp/'Release10'
    for sub in ('workers','gateway'):shutil.copytree(APP/sub,app/sub)
    splitter=app/'gateway/clause_splitter.py';gateway=app/'gateway/session_orchestrator.py'
    assert audit.fingerprint(splitter)==ORIGINAL and audit.fingerprint(gateway)==GATEWAY
    subprocess.run(['patch','-F','0','-p1','-f','-i',str(PATCH)],cwd=app,check=True)
    assert audit.fingerprint(gateway)==GATEWAY
    cfg=json.loads((ROOT/'F10.json').read_text());assert cfg['APP_VARIANT']=='Release10'
    cfg.update(APP_VARIANT=str(app),CLAUSE_EARLY_SECOND='1')
    arm=tmp/'candidate';arm.with_suffix('.json').write_text(json.dumps(cfg))
    return str(arm),audit.fingerprint(splitter)


def feed(session,deltas,env):
    with patch.dict(os.environ,env,clear=True):
        split=session._make_clause_splitter();result=[]
        def take(c,n):
            if c:
                result.append(dict(text=str(c),delta=n,continued=c.needs_continuation,candidates=session._tts_robust_candidates(c)))
        for n,d in enumerate(deltas,1):
            for c in split.feed(d):take(c,n)
        take(split.flush(),None)
    return result


def tests(old,new,env):
    off={**env,KEY:'0'};on={**env,KEY:'1'}
    head='好的，小明。';tail='喜欢芒果哦。';piece='记得你住在北京，'
    for sign in '，。；！？':
        segment='收到请您确认'+sign
        for stream in ([head,segment,tail],list(head+segment+tail),[head+segment,tail]):
            a=feed(old,stream,off);b=feed(new,stream,on)
            assert a==feed(new,stream,off) and a[0]==b[0] and len(a)==2 and len(b)==3
            assert b[1]['text']==segment and b[1]['continued'] is False
            assert ''.join(c['text'] for c in b)==''.join(stream)
    for bundled in ('喜欢','最','请告诉','我'):
        stream=[head,piece[:-1],piece[-1]+bundled,tail]
        b=feed(new,stream,on);assert b[1]['text']==piece and b[1]['delta']==3
        assert ''.join(c['text'] for c in b)==''.join(stream)
    for x in ('太短了，','请确认一下，','九点三十分：','收到请您确认、','收到请您确认：',
              '现在3.14元，','价格为1,250元，','20%>9%，','3*5=15，','09:35，','-3.5℃，','G102次，',
              '### **列表**，','第一项\n','收到请您确认,','收到请您确认，四个汉字','记得你住在北京，喜欢芒果哦。'):
        stream=[head,x,tail];assert feed(old,stream,off)==feed(new,stream,on),stream
    for h in ('现在我们来看看结果。','苹果香蕉草莓、','接下来请看：'):
        stream=[h,piece,tail];assert feed(old,stream,off)==feed(new,stream,on)
    third=[head,'现在开始下一项测试。',piece,tail]
    assert feed(old,third,off)==feed(new,third,on)
    disabled={**on,'CLAUSE_NEXT_SOFT_MIN_CHARS':'0'}
    assert feed(old,[head,piece,tail],disabled)==feed(new,[head,piece,tail],disabled)
    # Splitting a short final residue is a known risk, not a predicted improvement.
    assert [c['text'] for c in feed(new,[head,piece,'好。'],on)]==[head,piece,'好。']
    return True


def replay(name,old,new,env):
    archive=ROOT/'runs'/audit.simple(name)
    path=archive/'voice.jsonl';raw=[json.loads(line) for line in path.read_text().splitlines()]
    result=[];skipped=[];broad_changes=[];unchanged=0;before_done=0;actual=0;count=0
    before_calls=after_calls=broad_calls=0;unique=set()
    for r in raw:
        if r['group']=='interrupt' or r.get('multi_epoch') or r.get('error') or r.get('replies')!=1:
            skipped.append(r['id']);continue
        ds=[(t,c['delta']) for t,c in r['events'] if c['type']=='llm_delta']
        deltas=[d for _,d in ds];assert ''.join(deltas).strip()==r['reply'],r['id']
        ev=[(t,c) for t,c in r['events'] if c['type']=='tts_clause']
        original=[c['text'] for t,c in ev]
        off={**env,KEY:'0'};on={**env,KEY:'1'}
        a=feed(old,deltas,off);b=feed(new,deltas,on)
        assert a==feed(new,deltas,off) and a[:1]==b[:1],r['id']
        broad=feed(old,deltas,{**off,'CLAUSE_NEXT_SOFT_MIN_CHARS':'7'})
        if broad!=a:broad_changes.append(r['id'])
        before_calls+=len(a);after_calls+=len(b);broad_calls+=len(broad)
        count+=1;unique.add(r['reply'])
        matches=original==[c['text'] for c in a];actual+=matches
        if name in ('fitF10','fitFlow09'):assert matches,(name,r['id'],original,a)
        if matches and len(a)>1 and a[1]['delta'] is not None:
            before_done+=int(ds[a[1]['delta']-1][0]<=ev[0][0])
        if a==b:unchanged+=1;continue
        assert len(a)>1 and len(b)>1 and b[1]['delta'] is not None
        assert re.fullmatch(r'[一-龥]{6,7}[，。；！？]',b[1]['text'])
        assert ''.join(x['text'] for x in a)==''.join(x['text'] for x in b),(name,r['id'],a,b)
        assert a[1]['delta'] is None or b[1]['delta']<a[1]['delta']
        # Never count trace milliseconds from another split policy. A shifted
        # TTS stop/resume boundary would invalidate the original delta clock.
        item=dict(id=r['id'],input_sha=r['sha256'],reply=r['reply'],matches_recorded_split=matches,
                  before=a[:4],after=b[:4],before_calls=len(a),after_calls=len(b),
                  before_second_delta=a[1]['delta'],after_second_delta=b[1]['delta'],
                  short_new_tail=[c['text'] for c in b[2:] if len(re.findall(r'\w',c['text']))<6 and c['text'] not in [z['text'] for z in a]])
        if matches and name in ('fitF10','fitFlow09'):
            first_done=ev[0][0];ta=ds[a[1]['delta']-1][0] if a[1]['delta'] else None;tb=ds[b[1]['delta']-1][0]
            item.update(first_done_event_ms=first_done,old_delta_ms=ta,new_delta_ms=tb,
                        observed_delta_window_ms=max(0,ta-max(first_done,tb)) if ta is not None else None,
                        actual_boundary=audit.inspect(archive,r)['edges'][0])
        result.append(item)
    assert count==unchanged+len(result)
    return dict(voice_sha=audit.fingerprint(path),n=count,unique_replies=len(unique),skipped=skipped,
                unchanged=unchanged,baseline_text_matches=actual,second_ready_by_first_done_given_text_match=before_done,
                before_calls=before_calls,after_calls=after_calls,changed=result,broad_changes=broad_changes,broad_calls=broad_calls)


def main():
    if not __debug__:raise RuntimeError('assertions required')
    p=argparse.ArgumentParser();p.add_argument('extra',nargs='*');p.add_argument('--release',action='store_true');p.add_argument('--out',default='second.json');args=p.parse_args()
    assert re.fullmatch(r'[A-Za-z0-9_-]+\.json',args.out) and not (HERE/args.out).exists(),'choose a new output name'
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        arm,target=prepare(Path(tmp));old,env=test_numeric.load('F10');new,_=test_numeric.load(arm)
        assert [env[k] for k in ('CLAUSE_FIRST_MIN_CHARS','CLAUSE_FIRST_MAX_CHARS','CLAUSE_NEXT_MIN_CHARS','CLAUSE_NEXT_SOFT_MIN_CHARS','LLM_RESUME_AUDIO_MS')]==['5','16','8','9','0']
        assert tests(old,new,env)
        runs={name:replay(name,old,new,env) for name in dict.fromkeys((*audit.BASE,*args.extra))}
        for name,r in runs.items():
            print(name,r['n'],'matching',r['baseline_text_matches'],'changed',[(c['id'],c['before_second_delta'],c['after_second_delta'],c['after_calls']-c['before_calls'],c['short_new_tail'])for c in r['changed']], 'calls', (r['before_calls'],r['after_calls'],r['broad_calls']),'broad',r['broad_changes'])
        test_numeric.check(arm)
        if args.release:
            import check_release
            check_release.suite(arm)
        data=dict(patch=audit.fingerprint(PATCH),base=ORIGINAL,target=target,gateway=GATEWAY,script=audit.fingerprint(Path(__file__)),
                  config=audit.fingerprint(ROOT/'F10.json'),env=audit.fingerprint(ROOT/'B.env'),release=args.release,runs=runs)
        with (HERE/args.out).open('x') as f:json.dump(audit.rounded(data),f,ensure_ascii=False,indent=2,allow_nan=False)


if __name__=='__main__':main()
