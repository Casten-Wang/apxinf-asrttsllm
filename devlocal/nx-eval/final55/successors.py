"""Compare original expected successor to the single actual PCM source before follow-up."""
import sys,json,wave,statistics
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from final47.clock import Evidence,sha
from integration38.overlap import measure
from final48.join import table,line


def playback(folder,r,ev):
    expected=r['response']['epoch'];story=r['story_epoch'];floor=r['follow_floor']
    events=[e for e in r['events'] if e['order']<r['follow_order'] and story<e.get('epoch',0)<=floor]
    chunks=[p for p in r['timeline'] if p['order']<r['follow_order'] and p['epoch']!=story]
    assert all(p['accepted'] and p['end_ms']<=r['follow_start_ms'] for p in chunks)
    for f in r['files']:ev.add(folder/f)
    if expected in (None,story):
        assert not events and not chunks and r['cut_ms'] is None and floor==story
        projected=r;actual=None
    else:
        actual,={p['epoch'] for p in chunks}
        assert actual==floor and expected<=actual
        final,=[e['text'] for e in events if e['type']=='llm_final' and e['epoch']==actual]
        if actual!=expected:
            assert not r['passed'] and 'unexpected_successor_count' in r['issues']
            assert 'no_audible_pcm' in r['response']['issues'] and r['response']['pcm_ms'] is None
            assert len([e for e in events if e['type']=='barge_in'])==2
        # Only the renderer sees a projection. The original probe outcome and text are retained.
        projected=dict(r,response=dict(epoch=actual,reply=final,asr=' / '.join(e['text'] for e in events if e['type']=='asr_final')))
    m,clip=measure(folder,projected)
    m.update(expected=expected,played=actual,passed=r['passed'],issues=r['issues'],original=r['response'],cuts=sum(e['type']=='barge_in' for e in events))
    return m,clip


def main(root,out):
    assert __debug__ and not out.exists();ev=Evidence();ev.validate(root)
    for f in [__file__,'integration38/overlap.py','final47/clock.py','final48/join.py']:ev.add(f)
    groups=ev.read(root/'plan.json')['scenarios']['recovery'];rows=[];seen={};clips={}
    md=['# 插话后实际播放的回复','','从用户注入至下一次追问，核对所有排播包及原始音频。若一次插话产生两次打断，只在有且仅有一个后继轮次实际送出音频时重建。保留原预期轮、原协议失败和两次转写。右声道按收到的音频排播，左声道为用户输入，回声来自各自的播放。接话时间从用户末个活动窗到实际后继语音，包含协议失败轮。单位为毫秒。','']+table(['版本','主动通知','重复打断','主动探针通过','误停','重叠中位','实际接话中位','追问恢复'])
    detail=['']+table(['版本','输入','打断次数','预期轮 / 发声轮','协议通过','转写','实际回复前 35 字','接话','双声道'])
    for arm,prefix in groups.items():
        folder=P('runs',prefix+'-recovery');src=folder/'recovery.jsonl';group=[]
        for i,r in enumerate(ev.lines(src),1):
            m,clip=playback(folder,r,ev);key=r['id'];m.update(arm=arm,source=src.resolve().as_uri()+f'#L{i}');rows.append(m);group.append(m)
            if key!='echo':assert seen.setdefault(key,m['sha'])==m['sha']
            if not m['cuts']:continue
            f=out/(arm+'_'+key+'.wav');clips[f]=clip
            detail.append(line(arm,f"[{key}]({m['source']})",m['cuts'],f"{m['expected']} / {m['played']}",int(m['passed']),m['asr'],m['reply'][:35].replace('\n',' '),round(m['response_wait_ms']) if m['response_wait_ms'] is not None else '—',f'[试听]({f.resolve().as_uri()})'))
        p=[r for r in group if r['positive']];assert len(p)==4 and len(group)==8
        md.append(line(arm,sum(r['cuts']>0 for r in p),sum(r['cuts']>1 for r in p),sum(r['passed'] for r in p),sum(not r['positive'] and r['cuts']>0 for r in group),*[round(statistics.median(r[k] for r in p)) for k in ['old_and_user_ms','response_wait_ms']],sum(r['next_ok'] for r in group)))
    out.mkdir()
    for f,clip in clips.items():
        with wave.open(str(f),'wb') as w:w.setparams((2,2,24000,0,'NONE','NONE'));w.writeframes(clip.tobytes())
        with wave.open(str(f),'rb') as w:assert w.readframes(w.getnframes())==clip.tobytes()
    (out/'rows.json').write_text(json.dumps(rows,ensure_ascii=False,indent=1,allow_nan=False));(out/'report.md').write_text('\n'.join(md+detail)+'\n')
    for p in out.iterdir():ev.add(p)
    for path,h in ev.hashes.items():assert sha(P(path).read_bytes())==h
    (out/'checksums.json').write_text(json.dumps(ev.hashes,indent=1));print(*md,sep='\n')
if __name__=='__main__':main(*map(P,sys.argv[1:]))
