"""Read-only paired dialogue review including Joint60. Use --read for each completed ASR readback to require."""
import argparse,json,sys
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
import matrix17,voice_readback
from final50 import dialog as d
from final48.join import line,table
from final47.clock import Evidence,Inputs,sha
from readback import readback as rb
from integration32.recognition35 import norm
from matched import summarize

ARMS=dict(F32='cycle32',H42='hint42',Q45='quote45',U48='update48',J54='joint54',D43='codec53',J59='joint59',J60='joint60')
FITS={a:('fitD53' if a=='D43' else ('fit'+a if a!='J59' else 'fitJ59')) for a in ARMS}
FITS['J60']='fitJ60'
READ=dict(F32='rb32F',Q45='rbquote45',U48='rbUpdate48',J54='rbJoint54',D43='rbCodec53',J59='rbJ59',J60='rbJ60')

def analyze(ev,inputs,arm,base,require_read,out):
    prefix=ARMS[arm];root=P('runs',prefix+'-turns');fit=FITS[arm];paths=[];assert (root/'voice.jsonl').is_file();d.verify(arm,prefix,fit,'turns',False)
    for g in (root,P('runs',fit)):
        ev.add(g.name+'.log')
        for f in ('invocation.json','env.json','sha.json','memory.tsv','power.tsv','gw.log','voice.jsonl'):ev.add(g/f)
    ev.add(root/'starts.jsonl');ev.add(arm+'.json');raw=ev.lines(root/'voice.jsonl');assert [r['id'] for r in raw]==d.IDS
    if arm=='F32':ev.add(root/'voice.jsonl',d.BASE)
    if require_read:
        p=P('runs',READ[arm]);assert str(root) in matrix17.readproof(p);paths.append(p);ev.add(p.name+'.log')
        for f in ('invocation.json','env.json','sha.json','memory.tsv','power.tsv','readback_summary.json','readback.jsonl'):ev.add(p/f)
    proof=voice_readback.collect([(arm,root)],paths,P('reports/evidence/meeting10.json'))
    for f,h in proof['sha256'].items():ev.add(f,h)
    checks={x['source']:x for x in proof['rows']};assert len(checks)==28
    rows,hooks=d.audit(ev,inputs,arm,root,paths,out/(arm+'.csv'),base)
    for r,v in zip(rows,raw):
        c=checks[r['source']];assert c['id']==v['id']==r['id'] and c['reply']==v['reply'] and c.get('pcm_sha256')==r['pcm_sha256']
        assert c['status'] in (('verified','failed') if require_read else ('absent',))
        if c['status']=='failed':assert c['reported_status']=='no_output'
        scored=bool(c['scored'] and not {'non_eos','check_asr_provenance','empty_chunk'}.intersection(c['risks']))
        if scored:assert r['heard'] and r['readback_text']==c['heard'] and rb.score(c['reply'],c['heard'])==c['reply_score']
        cs=c['clauses'];promoted=[x for x in cs if x.get('hint42',{}).get('state')=='promoted']
        if arm in ('J54','H42','J59','J60'):assert all('hint42' in x for x in cs)
        exact=scored and c['reply_score']['edits']==0
        r.update(read_proof=c['readback'],read_ok=scored,read_exact=exact,risks=c['risks'],promoted=promoted,
                 input_ok=len(v['asr'])==1 and norm(v['asr'][0])==norm(v['ref']),clauses=cs,retries=sum(x['attempts']-1 for x in cs))
        r['all_ok']=r['semantic']=='明确' and r['joint'] and exact and r['input_ok']
    stats=dict(d.summarize(rows),gateway_hooks=hooks);main=[r for r in rows if not r['warmup']];health=summarize(root)
    if arm=='F32':d.self_check(ev,rows,stats)
    stats.update(resources={k:health[k] for k in ['min_available_MiB','peak_C','extra_swap_MiB']},read_requested=require_read,
        replay_scope_ok=stats['note_replay_ids']==list(d.TARGETS) and (set(hooks)=={26,28} if arm in ('J54','U48','J59','J60') else not hooks),
        promoted=[r['id'] for r in main if r['promoted']],promoted_retries=sum(e['attempts']-1 for r in main for e in r['promoted']),
        **{k:sum(r[k] for r in main) for k in ['read_ok','read_exact','input_ok','all_ok','retries']},
        kv_tokens=sum(r['cached'] or 0 for r in main),clauses=sum(len(r['clauses']) for r in main))
    if base:
        stats['changed']={k:[r['id'] for r in rows if not r['match'][k]] for k in ('asr','reply','pcm_sha256','history_sha256','history_commit')}
        for name,key in [('joint',lambda r:r['joint']),('good',lambda r:r['joint'] and r['semantic']=='明确')]:
            stats[name+'_gain']=[r['id'] for r in main if key(r) and not key(base[r['id']])]
            stats[name+'_loss']=[r['id'] for r in main if not key(r) and key(base[r['id']])]
    return rows,stats

def fmt(n):return '—' if n is None else str(round(n))
def names(g):return '、'.join(g) or '无'
def text(v):return (v or '—').replace('|','／').replace('\n',' / ')

def run(out,arms,reads):
    assert __debug__ and not out.exists() and out.parent==P('reports') and len(arms)==len(set(arms)) and arms[0]=='F32' and set(reads)<=set(arms)
    ev=Evidence();inputs=Inputs(ev);groups={};summary={}
    for f in [__file__,'final50/dialog.py','final47/clock.py','final48/join.py','matrix17.py','voice_readback.py','readback/readback.py','llm/update42/steps.py','matched.py','paced14/run.py','listening14.py','integration32/recognition35.py']:ev.add(f)
    out.mkdir()
    md=['# 连续对话逐轮交叉复核','','两段对话各 14 轮，前两轮用于建立历史，各计分 12 轮。首声从输入最后活动窗结束到客户端持续播放。限时要求播放合格且一秒内起声。沿用 F32 逐条语义核查，只对转写及答复相同的轮沿用标签。两处更正另按完整顺序核验，不能识别的变化留作人工复核。回读由 B 的 ASR 执行，破折号代表未纳入回读。最后一列还要求转写唯一且准确、回答明确、限时合格、音频回读与回答规范化相符。','']+table(['版本','首声 P50 / P95 ms','分句 / 重试','长断流','播放','限时','明确','明确且限时','回读可比 / 相符','四项通过'])
    for a in arms:
        base={r['id']:r for r in groups.get('F32',[])};g,s=analyze(ev,inputs,a,base,a in reads,out);groups[a]=g;summary[a]=s
        md.append(line(a,fmt(s['p50'])+' / '+fmt(s['p95']),str(s['clauses'])+' / '+str(s['retries']),s['long'],s['play'],s['joint'],s['explicit'],s['explicit_joint'],f"{s['read_ok']} / {s['read_exact']}" if a in reads else '—',s['all_ok'] if a in reads else '—'))
    md+=['','## 变动与历史','','变动相对 F32，覆盖全部 28 轮。历史差异包括上一轮真实回复变化。KV 只看 24 个计分请求，另列全部 28 轮与所报前缀长度不符的轮次。重排指会话中优先尝试上次成功的标点，括号内为重排后再次重试的次数。','']+table(['版本','转写变动','回复变动','历史变动','提交状态变动','PCM 变动','KV 命中 / token','KV 异常','更正请求消息数','重排','限时且明确新增 / 丢失'])
    for a,s in summary.items():
        md.append(line(a,*[names(s['changed'][k]) if 'changed' in s else '—' for k in ['asr','reply','history_sha256','history_commit','pcm_sha256']],f"{s['kv_hits']} / {s['kv_tokens']}",names(s['cache_anomalies']),s['gateway_hooks'] or '无',names(s['promoted'])+f" ({s['promoted_retries']})",names(s.get('good_gain',[]))+' / '+names(s.get('good_loss',[]))))
    md+=['','## 逐轮回放','','时长均为毫秒，音频链接指向原始合成样本，播放断流需查看时序。','']+table(['轮次','版本','首声','最大断流','播放 / 限时','语义','文本','回读','录音'])
    for i,k in enumerate(d.IDS):
        for a,g in groups.items():
            r=g[i];md.append(line(f"[{k}]({r['source']})",a,fmt(r['ms']),fmt(r['max_stall_ms']),f"{int(r['play'])} / {int(r['joint'])}",r['semantic'],text(r['reply']),text(r['readback_text']) if r['read_ok'] else '—',f"[音频]({r['audio']})" if r['audio'] else '—'))
    def save(n,v):
        with (out/n).open('x') as f:json.dump(v,f,indent=1,ensure_ascii=False,allow_nan=False)
    save('summary.json',summary);save('rows.json',[r for g in groups.values() for r in g]);(out/'report.md').write_text('\n'.join(md)+'\n')
    for p in out.iterdir():ev.add(p)
    for f,h in ev.hashes.items():assert sha(P(f).read_bytes())==h
    save('checksums.json',ev.hashes);print(*md[:len(arms)+5],sep='\n')
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('out',type=P);parser.add_argument('arms',nargs='+',choices=ARMS);parser.add_argument('--read',nargs='+',choices=READ,default=[]);a=parser.parse_args();run(a.out,a.arms,a.read)
