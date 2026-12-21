"""Match every synthesis attempt including disconnected retries against two fixed holdout runs."""
from pathlib import Path as P
import sys,json,re,subprocess,ast,numpy as np
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from direct18 import a,dist,pair,sha,load,summarize
from matched import identity
roots=[P('runs',tag) for tag in ('exact16C11','quiet32Q17')]
files={P(__file__),P('direct18.py'),P('matched.py'),P('tts/quiet17/check.py'),P('tts/quiet17/quiet.patch')}

def gate(d,arm):
    env,bins=identity(d,arm);inv=load(d/'invocation.json');assert (inv['parts'],inv['commands'])==('tts',['tts/thermal.py holdout'])
    s=summarize(d);log=P(d.name+'.log');assert s['exit_ok'] and not s['safety_stop'] and s['min_available_MiB']>6500 and s['peak_C']<84 and s['extra_swap_MiB']<32 and "reaped ['tts', 'probe']" in log.read_text()
    pace=list(map(json.loads,(d/'thermal.jsonl').read_text().splitlines()));assert [r['index'] for r in pace]==list(range(1,49)) and all(10000<r['start_mC']<=75800 for r in pace)
    base=P(inv['app']).parents[1];hashes=load(d/'sha.json');files.update([log,*[f for f in d.rglob('*') if f.is_file()]])
    for name in ['tts/thermal.py','tts/heldout.py','tts/clause_eval.py','tts/tts_probe.py',f'apps/{env["APP_VARIANT"]}/gateway/session_orchestrator.py',f'apps/{env["APP_VARIANT"]}/workers/qwen3_tts_server.py']:
        assert hashes[str(base/name)]==sha(P(name));files.add(P(name))
    return env,{k.replace('/Quiet17/','/Interrupt/'):v for k,v in bins.items() if P(k).name not in ('qwen3_tts_server.py','session_orchestrator.py','Q17.json','C11.json')}

def attempts(d,rows):
    lines=[l[8:] for l in (d/'tts.log').read_text().splitlines() if re.match(r'^\[q3tts\] (text=|request failed:|gateway stop=)',l)]
    result={};i=0
    for r in rows:
        n=r['retries']+1;l=lines[i:i+n];i+=n
        assert len(l)==n and l[-1].startswith('text=') and l[-1].endswith('complete=True'),(r['key'],l)
        text=ast.literal_eval(l[-1][5:].rsplit(' chunks=',1)[0]);assert r['gateway']['tts_text'].startswith(text),(text,r['gateway'])
        assert all(x.startswith(('gateway stop=no-onset chunks=3 ','request failed: BrokenPipeError','gateway stop=quiet-first-400 chunks=2 ')) for x in l[:-1])
        assert not any('quiet-first' in x for x in l[1:]);result[r['key']]=l
    assert len(lines)==i and len(result)==48
    return result

def main(out,read):
    assert __debug__ and not out.exists()
    (env,b),(other,c)=[gate(d,v) for d,v in zip(roots,['C11','Q17'])];assert b==c
    assert {k for k in env.keys()|other.keys() if env.get(k)!=other.get(k)}=={'TTS_QUIET400','APP_VARIANT','QWEN3_ASR_PY_ROOT'} and other['TTS_QUIET400']=='1'
    for f in ['gateway/session_orchestrator.py','workers/qwen3_tts_server.py']:
        original=P('apps/Interrupt',f);new=P('apps/Quiet17',f);modified=subprocess.check_output(['patch','-s','-o','-',str(original)],input=('--- a/'+f+'\n'+P('tts/quiet17/quiet.patch').read_text().split('--- a/'+f+'\n')[1].split('--- a/')[0]).encode());assert modified==new.read_bytes()
    rb=[P('runs/rbexact16'),P('runs/rbquiet32')] if read else []
    report=a.audit(roots,'holdout',rb);files.update(map(P,report['sha256']));assert len(report['rows'])==96
    x,y=report['rows'][:48],report['rows'][48:];before,after=[attempts(d,r) for d,r in zip(roots,[x,y])]
    assert not any('quiet-first' in l for ls in before.values() for l in ls)
    hits=[k for k,v in after.items() if 'quiet-first' in v[0]];assert all('stop=no-onset' in before[k][0] for k in hits)
    check=json.loads(subprocess.check_output([sys.executable,'-B','tts/quiet17/check.py','--audit']))['hold08T23'];assert hits==[z['id'] for z in check['hits']]
    raw=P('runs/hold08T23');files.add(raw/'results.json');one=[]
    for row in load(raw/'results.json')['rows']:
        pcm=raw/'pcm'/(row['key']+'_0.pcm');files.add(pcm);assert sha(pcm)==row['sha256'];samples=np.frombuffer(pcm.read_bytes(),'<i2').astype(float)
        if row['packet_samples'][0]==3840 and np.max(abs(samples[:3840]))<=16 and np.any(np.mean((samples[:15360//120*120][:len(samples)//120*120].reshape(-1,120)/32768)**2,axis=1)>.01**2):one.append(row['key'])
    pairs=[]
    for r,s in zip(x,y):
        assert r['run']==roots[0].name and s['run']==roots[1].name and r['valid'] and s['valid'] and r['eligible'] and s['eligible']
        assert all(r[k]==s[k] for k in ('key','sha256','gateway','text','samples','spoken'))
        pairs.append(dict(key=r['key'],hit=r['key'] in hits,old=before[r['key']],new=after[r['key']],pcm=r['sha256'],delta={k:s[k]-r[k] for k in ('first_ms','web_sustained_ms','total_ms')},readback=[r['heard'],s['heard']]))
    md=['# 400 ms 极静音提前重试的同文验证','', 'C11 和 Q17 各 48 句，单遍独立网关分句。逐项比对合成服务日志、分包与输出。两版所有最终 PCM、候选文本、重试次数及终态逐句相同。以下为从文本提交开始的中位 / P95，单位 ms。持续首声按网页排播估算。','', '|版本|首包|持续首声|总耗时|单次断流超过 300 ms|持续首声 ≤ 1 s 且无长断流|额外尝试|','|---|---|---|---|---|---|---|']
    for arm,g in zip(['C11','Q17'],[x,y]):
        md.append('|'+arm+'|'+'|'.join(pair(dist(r[k] for r in g)) for k in ('first_ms','web_sustained_ms','total_ms'))+f"|{sum(bool(r['web_stalls_300']) for r in g)}|{sum(not r['web_stalls_300'] and r['web_sustained_ms']<=1000 for r in g)}/48|{sum(r['retries'] for r in g)}|")
    md+=['','|Q17 减 C11|句数|首包差|持续首声差|总耗时差|','|---|---|---|---|---|']
    for arm,g in [('全量',pairs),('提前重试',[p for p in pairs if p['hit']]),('其余',[p for p in pairs if not p['hit']])]:
        md.append(f'|{arm}|{len(g)}|'+'|'.join(pair(dist(p['delta'][k] for p in g)) for k in pairs[0]['delta'])+'|')
    md+=['',f"命中 {len(hits)} 句，包括 {'、'.join(hits)}。这些尝试在 C11 都因未起声被中断。两版日志中出现的断管请求各 {sum('BrokenPipe' in l for ls in before.values() for l in ls)} 和 {sum('BrokenPipe' in l for ls in after.values() for l in ls)} 次，全部发生在备用尝试完成之前。",'',f"T23 直连原始音频离线重放中，仅凭首包峰值 ≤16 会拦下 {len(one)} 句在前 640 ms 内起声的录音。两包规则与实际命中集合相同，其中 {'、'.join(v['id'] for v in check['hits'] if v['has_later_activity'])} 更晚有活动，原 640 ms 策略也会重试。该集合已用于静音规则排查，不能据此估计未见语料误杀率。整机 F37 另测。",'']
    if read:
        assert not report['notes'];md+=[f"回读状态及逐句文本见明细。两侧回读文本一致 {sum(r['heard']==s['heard'] and r['heard'] is not None for r,s in zip(x,y))}/48。相同波形会保留对照中的发音问题。"]
    else:md+=['本次未纳入回读。结果仅用于验证重试行为和波形。']
    out.mkdir();(out/'report.md').write_text('\n'.join(md)+'\n');(out/'details.json').write_text(json.dumps(dict(pairs=pairs,one_packet_risks=one,check=check,rows=report['rows']),ensure_ascii=False,indent=1,allow_nan=False));files.update(out.iterdir());(out/'checksums.json').write_text(json.dumps({str(p):sha(p) for p in sorted(files)},indent=1));print('\n'.join(md))
if __name__=='__main__':main(P(sys.argv[1]),sys.argv[2:]==['--read'])
