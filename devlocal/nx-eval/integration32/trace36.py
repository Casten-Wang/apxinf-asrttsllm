"""Verify trace-to-client ownership before summarizing asynchronous ASR work."""
import hashlib,json,sys
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
import assess, matched
from asr.trace30 import analyze as tr
from asr.queue36 import make_gate
IDS='w00_weather w03_fruits n02_short_command w_10s q_e08 w_30s p04_long_pause600 n06_open_pause1000'.split()
CAT=P('catalog.json');TAIL=P('runs/semProbe/tails.json')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def load(p):return json.loads(p.read_bytes())
def lines(p):return list(map(json.loads,p.read_bytes().splitlines()))
def verify(arm,label,files):
    root=P('runs',label);inv=load(root/'invocation.json');cmd='voice.py '+' '.join(IDS)
    assert inv['commands']==['paced14/'+cmd];matched.admit(arm,label,IDS)
    cfg,hashes=matched.identity(root,arm);assert cfg['ASR_REQUEST_TRACE30']=='1'
    if arm=='P36':
        before,h=matched.identity(P('runs/trace31'),'Tr31')
        assert {k for k in set(cfg)|set(before) if cfg.get(k)!=before.get(k)}=={'APP_VARIANT','QWEN3_ASR_PY_ROOT','ASR_PACE_LONG_PCM'}
        assert cfg['ASR_PACE_LONG_PCM']=='1' and cfg['APP_VARIANT']=='Pace36'
        assert cfg['QWEN3_ASR_PY_ROOT']==before['QWEN3_ASR_PY_ROOT'].replace('/Trace31/', '/Pace36/')
        def same(h):return {k.replace('/Trace31/','/Pace36/'):v for k,v in h.items() if not k.endswith(('/Tr31.json','/P36.json','/'+make_gate.GW))}
        assert same(hashes)==same(h)
        assert P('apps/Pace36',make_gate.GW).read_text()==make_gate.render(P('apps/Trace31',make_gate.GW).read_text(),True)
    for script in ('paced14/voice.py','meeting10/meeting_probe.py'):
        assert load(root/'sha.json')[str(P(inv['app']).parents[1]/script)]==sha(P(script))
    catalog={x['id']:x for x in load(CAT)};raw=lines(root/'voice.jsonl');steps=lines(root/'starts.jsonl')
    assert len(steps)==matched.validate_rows(cmd,raw,catalog)==len(IDS)
    score=assess.read_run(arm,root,catalog,load(TAIL));assert len(score)==len(IDS)
    files.update([P(label+'.log'),P(arm+'.json'),*root.glob('*.wav'),*(root/x for x in ('starts.jsonl','voice.jsonl','gw.log','asr.log','invocation.json','sha.json','env.json','memory.tsv','power.tsv'))])
    sessions=[e for e in tr.read(root/'gw.log',False) if e['event']=='session'];a=tr.audit(root)
    assert len(a['turns'])==len(sessions)==len({s['sid'] for s in sessions})==len(steps)
    assert not any(x for k,x in a['unmatched'].items() if k!='engine')
    rows=[]
    for i,(s,r,x,m) in enumerate(zip(sessions,raw,steps,score)):
        assert all(x[k]==r[k]==m[k] for k in ('id','tag','eos')) and r['id']==IDS[i]
        assert 10000<x['temp_mC']<=75800 and x['avail_kib']>2400*1024
        t,=[t for t in a['turns'] if t['sid']==s['sid']];c,=t['commits'];assert not t['cancels']
        jobs=[j for j in a['jobs'] if j['sid']==s['sid']];j,=[j for j in jobs if j['fate']=='selected']
        assert s['t']<=x['start']*1e9<=min(z['launch_ns'] for z in jobs)<=c['t']<=j['selected_ns']
        assert i==len(steps)-1 or j['selected_ns']<sessions[i+1]['t']
        v,=[e for _,e in r['events'] if e['type']=='asr_final']
        assert c['epoch']==j['final_epoch']==v['epoch']==r['metrics']['epoch'] and c['candidate']==j['job']
        assert v['trigger']==f"{c['reason']}(sil={c['sil']})" and v['text']==r['asr'][0]
        assert c['samples']-j['samples']==(c['sil']-j['sil'])*256 and j['samples']%256==0
        calls=[z for z in a['requests'] if z['sid']==s['sid']];used=[z for z in calls if z['selected_decoded']]
        assert used and all(z['engine_ok'] and z['overlap_ns']!=None for z in used) and sum(z['n'] for z in used)==j['samples']
        def union(key):return tr.union_ns((z['engine_end_ns']-z[key],z['engine_end_ns']) for z in calls if z[key])
        def ms(ns):return round(ns/1e6,2)
        def duration(z):return dict(role=z['role'],samples=z['n'],wait_ms=ms(z['post_to_engine_ns']),overlap_ms=ms(z['overlap_ns']),engine_ms=ms(z['engine_ns']),launch_to_send_ms=ms(z['send_ns']-next(y['launch_ns'] for y in jobs if y['job']==z['job'])))
        rows.append(dict(arm=arm,id=r['id'],ref=r['sha256'],asr=hashlib.sha256(v['text'].encode()).hexdigest(),edits=m['asr_edits'],reason=v['trigger'],
             resume=[e['sil'] for e in t['resumes']],spec=sum(y['role']=='spec' for y in jobs),sent=len(calls),unknown=sum(z['engine_ns'] is None for z in calls),
             expired_ns=union('expired_spec_tail_ns'),after_cancel_ns=union('engine_after_cancel_ns'),used=list(map(duration,used)),
             final=m['asr_final_ms'],postcommit=m['asr_wait_ms'],sustained=m['speech_to_sustained_ms'],maxgap=m['web_max_stall_ms'],
             link=(root/'voice.jsonl').resolve().as_uri()+f'#L{i+1}'))
    assert sum(r['expired_ns'] for r in rows)==a['observed_expired_spec_tail_ns']
    return dict(rows=rows,trace=a,resources=matched.summarize(root))

def main(out,pair):
    assert __debug__ and not out.exists()
    files={CAT,TAIL,P(__file__),P(tr.__file__),P(make_gate.__file__),P('assess.py'),P('matched.py'),P('playout.py'),P('readback/score.py')}
    group=[verify('Tr31','trace31',files)]
    if pair:group.append(verify('P36','pace36',files))
    md=['# 长句推测识别占用追踪','','同机单调时钟。每组 8 条输入各一次。按会话边界、客户端起始时间、帧数、提交轮次和触发原因核对。Tr31 是打开跟踪的独立诊断版。P36 若列出，仅改动长 PCM 请求调度。均与 F32 分开。',
        '', '时间单位为毫秒。过期占用按说话恢复、网关放弃后仍在引擎内的区间取并集。未知代表缺引擎记录的请求，未计入占用。HTTP 等待包含调度和传输，重合仅度量其中与过期推理相交的部分。多段按前缀、后缀顺序分别列出。终稿从文件末包计时，持续声从末个活动窗计时。',
        '', '|版本|输入|恢复次数|发送 / 未知|过期占用|入选任务启动至发送|HTTP 至引擎|重合|判停后等待|终稿|持续声|错字数|','|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for bundle in zip(*(g['rows'] for g in group)):
        assert len({r['ref'] for r in bundle})==1
        for r in bundle:
            def seq(k):return ' / '.join(str(y[k]) for y in r['used'])
            md.append('|'+'|'.join(map(str,[r['arm'],f"[{r['id']}]({r['link']})",len(r['resume']),f"{r['sent']} / {r['unknown']}",round(r['expired_ns']/1e6,2),seq('launch_to_send_ms'),seq('wait_ms'),seq('overlap_ms'),r['postcommit'],r['final'],r['sustained'],r['edits']]))+'|')
    md.extend(['','时间重合无法直接换算成体验提升。前缀计算可与说话并行。HTTP 协程取消与网关放弃结果分别记录，后者可发生在 HTTP 返回之后。跟踪也会引入额外开销。'])
    if pair:
        md+=['','## 逐条差值','', '下表为 P36 减 Tr31。启动至发送包含网关主动等待，前缀复用时还包含等待前缀返回的时间。','','|输入|转写相同|终稿变化|持续声变化|最大断流变化|','|---|---|---:|---:|---:|']
        for a,b in zip(*(g['rows'] for g in group)):
            def diff(k):return round(b[k]-a[k],2) if None not in (a[k],b[k]) else '未知'
            md.append('|'+'|'.join(map(str,[a['id'],a['asr']==b['asr'],diff('final'),diff('sustained'),diff('maxgap')]))+'|')
    out.mkdir();(out/'report.md').write_text('\n'.join(md)+'\n');(out/'trace.json').write_text(json.dumps(group,indent=1,ensure_ascii=False))
    files.update(out.iterdir());(out/'checksums.json').write_text(json.dumps({str(p):sha(p) for p in sorted(files)},indent=1));print('\n'.join(md))
if __name__=='__main__':main(P(sys.argv[1]),sys.argv[2:]==['--pair'])
