"""Reconcile input recognition, full-window playout and client event times. Local only."""
import sys,json,hashlib,statistics as st,collections,math
from pathlib import Path as P
from urllib.parse import urlsplit,unquote
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from integration32.recognition35 import tally,load,check

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def key(r):return (r.get('scene',r.get('scenario')),r['arm'],r['id'],r['sha256'],r['eos'])
def fmt(v):return '—' if v is None else f'{v:.1f}'
def med(v):return fmt(st.median(v)) if v else '—'
def ends(v):return med(v)+' / '+fmt(sorted(v)[math.ceil(.95*len(v))-1]) if v else '—'
def line(*a):return '|'+'|'.join(map(str,a))+'|'
def table(head):return [line(*head),line(*['---']*len(head))]

def stage_times(a,clock,v):
    # Keep signed file-relative time until the input's tail has been added.
    z=a[clock]
    if z['ms'] is None:
        assert not z['playback'] and not z['joint1000']
        return None
    onset=a['signed_file_ms']
    tail=a[{'reference':'reference_tail_ms','actual':'input_tail_ms'}[clock]]
    assert onset is not None and tail is not None and tail>=0
    assert z['ms']>=0 and abs(onset+tail-z['ms'])<.02 and a['observed']
    packets=v.get('timeline') or []
    assert len({e for _,e,_ in packets})==1
    (t,)=[x for x,e in v['events'] if e['type']=='asr_final']
    first=packets[0][0]
    assert all(math.isfinite(k) for k in (tail,t,first,onset)) and first<=onset+.02
    return tail,t,first,onset

def run(rec,audit,out,clock='actual'):
    assert __debug__ and not out.exists() and clock in ('reference','actual')
    files={P(__file__),P('integration32/recognition35.py'),P('integration32/startup.py')}
    for d in rec,audit:
        p=d/'checksums.json';files.add(p);data=load(p);assert str(d/'rows.json') in data
        for f,h in data.items():check(P(f),h)
    raw=load(rec/'rows.json');checked=[r for r in load(audit/'rows.json') if not r['warmup']];by={key(r):r for r in checked}
    assert len(by)==len(checked)==len(raw)==len({key(r) for r in raw})
    groups=collections.defaultdict(list);pairs=collections.defaultdict(dict);changes=[]
    for r in raw:
        a=by.pop(key(r));assert a['source']==r['source'];z=a[clock];old=(r['play'],r['fast'])
        r.update(clock=clock,ms=z['ms'],play=z['playback'],both=r['exact'] and z['playback'],fast=r['exact'] and z['joint1000'],joint=z['joint1000'],long=(a['max_stall_ms'] or 0)>300,align=a['alignment'],reason=a['playback_exclusions'],strict=a['strict'])
        if old!=(r['play'],r['fast']):changes.append(line(r['scenario'],r['arm'],r['id'],old,(r['play'],r['fast'])))
        u=urlsplit(r['source']);p=P(unquote(u.path));assert u.scheme=='file' and not u.netloc and p.is_relative_to(P('runs').resolve());check(p,a['source_voice_sha256']);files.add(p)
        v=json.loads(p.read_text().splitlines()[int(u.fragment[1:])-1]);assert (v['id'],v['sha256'],v['asr'])==(r['id'],r['sha256'],r['asr'])
        r['reply']=v['reply'];r['seconds']=v['sec'];r['stages']=None
        timing=stage_times(a,clock,v)
        if timing is not None:
            tail,t,first,onset=timing
            clauses=[e for _,e in v['events'] if e['type']=='tts_clause']
            m=v.get('metrics') or {}; attempts=clauses[0].get('attempts') if clauses else None
            r.update(stages=[tail,t,first-t,onset-first],first=first+tail,ttfa=m.get('ttfa_ms'),attempts=attempts,adopt=m.get('spec_adopt'),source_type=m.get('reply_source','model') if 'llm_ttft_ms' in m else m.get('reply_source','unknown'),tail_cut=any(c.get('tail_cut') for c in clauses))
            assert abs(sum(r['stages'])-z['ms'])<.02
        groups[r['scenario'],r['arm']].append(r);pairs[r['scenario'],r['id'],r['sha256'],r['eos']][r['arm']]=r
    assert not by
    title='实录末音' if clock=='actual' else '可重建输入用干净原音末音，其余沿用实录'
    md=['# 识别、出声与连续播放','',title+'。每个场景保留全部计分输入。交集要求单次识别文本归一后一致，且播放通过。限时再要求持续出声不超过一秒。未判断答案语义。','']+table(['场景','版本','计划','无转写','多次','错字 / 总字数','一致','播放','交集','交集且限时'])
    stages=['','## 从末音到持续出声的等待','','各段取同组均值，单位为毫秒。取整前四段之和为平均等待。只统计末音可测且能持续出声的轮次，允许答案有误。首包和首声列为从末音计的中位数 / P95。网关 TTFA 仅列上报值中位数和条数。','']+table(['场景','版本','轮数','尾段','末帧至定稿','定稿至首包','首包至持续声','均值','首包','持续声','网关 TTFA（条数）'])
    trial=['','## 首句重试分组','','每格给出可测条数及用户首声 P50 / P95，单位毫秒。首句句长、文本、投机命中等因素不受控。组间差值不能直接视为重试的因果代价。','']+table(['场景','版本','首试','重试','次数未知'])
    for (name,arm),rows in groups.items():
        md.append(line(name,arm,*tally(rows)));s=[r for r in rows if r['stages']];
        if not s:continue
        mean=lambda g:fmt(st.mean(g));rep=[r['ttfa'] for r in s if r['ttfa'] is not None];stages.append(line(name,arm,len(s),*[mean(r['stages'][j] for r in s) for j in range(4)],mean(r['ms'] for r in s),ends([r['first'] for r in s]),ends([r['ms'] for r in s]),f'{med(rep)} ({len(rep)})'))
        def cell(f):
            vs=[r['ms'] for r in s if f(r['attempts'])];return str(len(vs))+' · '+ends(vs)
        trial.append(line(name,arm,cell(lambda n:n==1),cell(lambda n:(n or 0)>1),cell(lambda n:not n)))
    delta=['','## 同输入 B 与 F32 配对','','按输入编号、摘要和结束方式配对。首声只比较两者可测的输入。时限得失按全部输入统计，要求播放通过且在一秒内持续出声。相同转写和回复不保证先前上下文相同。','']+table(['场景','总数','均可测','首声差中位数 ms','F32 更快','同转写及回复数','同文首声差 ms','新增限时通过','失去限时通过'])
    for scene in sorted({k[0] for k in pairs}):
        matched=[(g['B'],g['F32']) for k,g in pairs.items() if k[0]==scene and {'B','F32'}<=g.keys()]
        if not matched:continue
        assert len(matched)==len(groups[scene,'B'])==len(groups[scene,'F32']);d=[];same=[]
        for x,y in matched:
            if None in (x['ms'],y['ms']):continue
            d.append(y['ms']-x['ms']);
            if x['reply']==y['reply'] and x['asr']==y['asr']:same.append(d[-1])
        delta.append(line(scene,len(matched),len(d),med(d),sum(v<0 for v in d),len(same),med(same),sum(y['joint'] and not x['joint'] for x,y in matched),sum(x['joint'] and not y['joint'] for x,y in matched)))
    md+=stages+trial+delta+['','## 相对旧表的判定变化','','依次为播放合格、识别一致且播放限时通过。','']+(table(['场景','版本','编号','原值','新值'])+changes if changes else ['无变化。'])
    out.mkdir();(out/'rows.json').write_text(json.dumps(raw,ensure_ascii=False,indent=1,allow_nan=False));(out/'report.md').write_text('\n'.join(md)+'\n');files.update(out.iterdir());(out/'checksums.json').write_text(json.dumps({str(f):sha(f) for f in sorted(files)},indent=1));print(out)
if __name__=='__main__':run(*map(P,sys.argv[1:4]),*sys.argv[4:])
