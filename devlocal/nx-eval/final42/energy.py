"""Reproduce phase energy and all-request totals from the frozen single-model runs."""
from pathlib import Path as P
import json,hashlib,sys,math
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from resources import summarize,read

GROUPS={'ASR':['asrA','asrB','asr33F'],'LLM':['llmA','llmB','llm33F'],
        'TTS 直连':['hold08A','hold08B','hold33F32'], 'TTS 网关':['clause09'+k for k in 'AB']+['clause33F32']}
files={P(__file__),P('resources.py'),P('readback/score.py')}
def sha(p):
    files.add(p)
    return hashlib.sha256(p.read_bytes()).hexdigest()
def load(p):
    files.add(p)
    return json.loads(p.read_bytes())

def measure(group,arm,label):
    d=P('runs')/label
    inv,env,hashes=(load(d/(key+'.json')) for key in ('invocation','env','sha'))
    part=group.split()[0].lower()
    assert (inv['arm'],inv['parts'])==(arm,part)
    cmd=inv['commands'][0];phase=cmd.split()[0];src=P(inv['app']).parents[1]
    assert hashes[str(src/phase)]==sha(P(phase))
    mixed=label=='asrB'
    assert len(inv['commands'])==(3 if mixed else 1)
    s=summarize(d);files.update(map(P,s['sha256']))
    assert s['exit_ok'] and not s['safety_stop'] and s['peak_C']<84 and s['extra_swap_MiB']<32 and s['min_available_MiB']>5000
    assert f"reaped ['{part}', 'probe']" in P(label+'.log').read_text()
    cooldown=None
    if part=='tts':
        assert cmd=='tts/thermal.py '+('direct' if group.endswith('直连') else 'holdout')
        ref=P('reports/evidence/hold48-pre.json')
        assert sha(ref)==P('reports/evidence/hold48-pre.sha256').read_text().split()[0]
        files.add(P('reports/evidence/hold48-pre.sha256'))
        obj=load(d/'results.json');rows=obj['rows'];inputs=[(r['key'],obj['texts'][r['key']]) for r in rows]
        assert inputs==[(r['key'],r['text']) for r in load(ref)['items']] and len(rows)==48
        f=d/'thermal.jsonl';files.add(f);steps=list(map(json.loads,f.read_text().splitlines()))
        assert [r['index'] for r in steps]==list(range(1,49)) and all(10000<r['start_mC']<=75800 for r in steps)
        cooldown=sum(r['wait_s'] for r in steps)
        for r in rows:
            f=d/'pcm'/(r['key']+'_0.pcm');assert sha(f)==r['sha256'] and f.stat().st_size==2*r['samples']
        assert env['TTS_VOICEPACK'].endswith('/vp_17')
    elif part=='asr':
        obj=load(d/'asr.json');rows=obj['items'];assert len(rows)==448 and obj['complete'] and obj['config']['mode']=='pcm'
        assert obj['manifest_sha256']==sha(P('asr/manifest.jsonl')) and all(r['ok'] for r in rows)
        inputs=[(r['id'],r['sha256'],r['ref']) for r in rows]
    else:
        obj=load(d/'common.json');rows=obj['rows'];assert cmd=='llm/common.py' and obj['complete'] and len(rows)==24
        inputs=[(r['topic'],r['turn'],r['request_sha256']) for r in rows]
    assert len(set(inputs))==len(rows)
    times=[r['wall_ms' if part=='asr' else 'total_ms'] for r in rows];assert min(times)>0
    section=s['phases'][phase];power=section['power'];span=section['span_s']
    samples=[r for r in read(d/'power.tsv') if r['phase']==phase]
    assert len(samples)==power['samples'] and all(float(r['vdd_in_mW'])>0 for r in samples)
    assert abs(float(samples[-1]['sec'])-float(samples[0]['sec'])-power['seconds'])<1e-5
    assert abs(span-power['seconds'])<1.5 and sum(times)/1e3+(cooldown or 0)<span+1.5
    return dict(group=group,arm=arm,label=label,n=len(rows),request_s=sum(times)/1000,cooldown_s=cooldown,
                model=env[part.upper()+'_MODEL_DIR'],voice=env['TTS_VOICEPACK'] if part=='tts' else None,
                input_hash=hashlib.sha256(json.dumps(inputs).encode()).hexdigest(),mixed=mixed,
                phase_s=None if mixed else span,rail=None if mixed else power,
                min_MiB=s['min_available_MiB'],extra_swap_MiB=s['extra_swap_MiB'],peak_C=s['peak_C'])

def main(out):
    assert __debug__ and not out.exists()
    entries=[];md=['# 单模型批次负载与板级功耗','',
    '每组三版逐项核对输入和顺序。请求和包含全部请求，保留静音、失败和重试耗时。直连与网关合成分别测量，不含上游等待。冷却为请求外主动等待。探针阶段含准备、冷却与写盘，不含模型启动。温度与内存覆盖整个进程。','',
    '整板 VDD_IN 约每 0.5 秒采样。同阶段相邻读数按梯形积分，检查采样无超过 1.5 秒的缺口。功率峰值为采样峰值。未扣除空闲功耗，不能当作模型净能耗。LLM 的采样跨度很短，首尾漏采影响大。B 识别阶段另含开发子集，省略混合阶段能耗及时间。','',
    '|任务|版本|条数|请求和 s|冷却 s|探针阶段 s|采样跨度 s|均值 / 峰值 W|实测 J|最低可用 MiB|峰温 °C|新增交换 MiB|',
    '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    fmt=lambda x:'—' if x is None else f'{x:.2f}'
    for group,labels in GROUPS.items():
        batch=[measure(group,arm,label) for arm,label in zip(('A','B','F32'),labels)]
        assert len({(r['model'],r['voice'],r['input_hash']) for r in batch})==1
        entries+=batch
        for r in batch:
            p=r['rail'] or {};row=[group,r['arm'],str(r['n']),*(fmt(r[k]) for k in ('request_s','cooldown_s','phase_s')),fmt(p.get('seconds')),
             (fmt(p.get('mean_W'))+' / '+fmt(p.get('peak_sample_W'))) if p else '—',fmt(p.get('joules')),*(fmt(r[k]) for k in ('min_MiB','peak_C','extra_swap_MiB'))]
            md.append('|'+'|'.join(row)+'|')
    out.mkdir();(out/'report.md').write_text('\n'.join(md)+'\n');(out/'rows.json').write_text(json.dumps(entries,ensure_ascii=False,allow_nan=False,indent=2))
    files.update(out.iterdir());(out/'checksums.json').write_text(json.dumps({str(p):sha(p) for p in sorted(files)},indent=1));print(*md[-12:],sep='\n')
if __name__=='__main__':main(P(sys.argv[1]))
