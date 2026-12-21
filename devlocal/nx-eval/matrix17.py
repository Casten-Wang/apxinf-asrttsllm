"""Create a new, verified snapshot from named, completed runs only. No board access."""
import argparse,contextlib,io,json,hashlib,sys,shlex
from pathlib import Path as P
import compare16 as cmp,experience16 as exp,listen_playback,voice_readback,matched
from queue17 import replay
from readback import readback
from collections import Counter
FIT={'B':'fitB03','Ah':'fitAh06'}
FIT['C11'],=(f.parent.name for f in P('runs').glob('fit*/invocation.json') if json.loads(f.read_text())['arm']=='C11')
NAMES={'common':'常规','hard':'困难','turns':'多轮','controls':'按键结束','meeting':'自然口语','barge':'插话','wire':'协议边界','recovery':'插话及恢复','extra':'扩展退化',**{'repeat-'+str(k):'重复 '+str(k) for k in range(1,4)}}
SPECIAL={'barge','wire','recovery'}
def link(text,d):return f'[{text}]({d.resolve().as_uri()})'
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def save(path,data):
    with path.open('x') as f:json.dump(data,f,ensure_ascii=False,indent=1,allow_nan=False)
def num(x):return '—' if x is None else str(round(x,1))
def pair(d):return '/'.join(num(d.get(k)) for k in ('median','p95'))
def readproof(d):
    meta=cmp.LOAD(d/'invocation.json');assert (meta['arm'],meta['parts'])==('B','asr')
    command,=meta['commands'];args=shlex.split(command);assert args[0]=='readback/readback.py' and args[1::2]==['--voice']*(len(args)//2) and len(args)%2
    r=matched.summarize(d);assert r['exit_ok'] and not r['safety_stop'] and r['min_available_MiB']>2400 and r['extra_swap_MiB']<32 and r['peak_C']<84
    assert "reaped ['asr', 'probe']" in P(d.name+'.log').read_text()
    cfg=cmp.LOAD(d/'env.json');base=cmp.LOAD(P('runs/fitB03/env.json'));key=cfg['ASR_SO_DIR']+'/apxinf_py.so'
    for k in ('ASR_SO_DIR','ASR_MODEL_DIR','ASR_TOKENIZER_DIR'):assert base[k]==cfg[k]
    assert cmp.LOAD(d/'sha.json')[key]==cmp.LOAD(P('runs/fitB03/sha.json'))[key]
    s=cmp.LOAD(d/'readback_summary.json');assert s['script_sha256']==sha(P(readback.__file__)) and not s['dry_run'] and s['asr_model_dir']==cfg['ASR_MODEL_DIR']
    expected=[(str(P(f)),row['line'],row['tag']) for f in args[2::2] for row in readback.voice_items(P(f))]
    actual=[(a['run'],a['line'],a['tag']) for a in map(json.loads,(d/'readback.jsonl').read_text().splitlines())]
    assert expected==actual and len(set(actual))==len(actual)
    return set(args[2::2])

def main(out,config,audio):
    if not __debug__:raise RuntimeError('assertions required')
    cfg=cmp.LOAD(config)
    assert cfg['scenarios'] and set(cfg)<={'scenarios','read'}
    assert len(set(cfg.get('read',[])))==len(cfg.get('read',[]))
    for part,arms in cfg['scenarios'].items():assert part in NAMES and arms and set(arms)<=FIT.keys()
    out.mkdir(parents=True,exist_ok=False);save(out/'plan.json',cfg)
    consumed=set()
    pages=[];health=[];probe=[];pairs=[];gaps=[];intro=[];allresults={};readpaths={P('runs',r):readproof(P('runs',r)) for r in cfg.get('read',[])}
    for part,arms in cfg['scenarios'].items():
        assert part in NAMES and arms
        entries=[f'{k}:{FIT[k]}:{v}' for k,v in arms.items()];dst=out/part
        src={arm:cmp.source(arm,FIT[arm],part,prefix,plans[part],catalog)[0] for arm,prefix in arms.items()}
        sources={str(d) for d in src.values() if d.parent==P('runs')}
        for d in src.values():
            if d.parent!=P('runs'):sources.update(str(P('runs',v['label'])) for v in cmp.LOAD(d/'sources.json'))
        reads=[d for d,runs in readpaths.items() if runs & sources]
        if part not in SPECIAL:consumed.update(reads)
        info=cmp.make(part,entries,dst,reads);raw=cmp.LOAD(dst/'summary.json');name=NAMES[part];ref=link(name,dst/'voice_report.md')
        allresults[part]={'health':info['summary']};intro.append(ref+' '+link('逐条',dst/('probes.csv' if part in ('wire','recovery') else 'rows.csv')))
        for arm,s in info['summary'].items():
            health.append(f"|{name}|{arm}|{s['valid']}/{s['planned']}|{s['passed']}|{num(s['min_MiB'])}|{num(s['max_C'])}|{num(s['extra_swap_MiB'])}|{num(s['mean_W'])}/{num(s['peak_W'])}|")
            if part in SPECIAL:
                z,=raw['runs'][arm].values();t=z.get('interrupt',{});c=t.get('cut_ms',{});follow=f"{z['follow_ok_all']}/{z['received']}" if part=='recovery' else '—'
                probe.append(f"|{ref}|{arm}|{z['passed']}/{z['received']}|{t.get('missed','—')}/{t.get('positive','—')}|{t.get('false','—')}/{t.get('negative','—')}|{num(c.get('p50'))}/{num(c.get('p95'))}|{t.get('stale_packets','—')}|{follow}|{z['failures']}|")
        if part in SPECIAL:continue
        if reads:
            proof=voice_readback.collect(list(src.items()),reads,cmp.CAT);save(dst/'readback_proof.json',proof)
            assert all(x['status'] in ('absent','verified') or (x['status']=='failed' and x.get('reported_status')=='no_output') for x in proof['rows'])
        detail=exp.analyze(dst,reads);allresults[part]['experience']=detail;save(dst/'experience.json',detail)
        if audio:
            listen_playback.make(dst/'rows.csv',dst/'audio',reads);intro[-1]+=' '+link('复听',dst/'audio/replay.md')
        with contextlib.redirect_stdout(io.StringIO()):q=replay.audit(dst)
        save(dst/'queue.json',q)
        for arm,s in detail['arms'].items():
            o=s['observed'];rb=s['readback'];n=o['n'];g=q[arm];assert len(g['rows'])==n
            base=g['summary'].get(0,{});gaps.append(f"|{name}|{arm}|{n}|{o['web_max_stall_ms_gt_0']}|{o['web_max_stall_ms_gt_300']}|{pair(o['web_underrun_ms'])}|{num(o['web_max_stall_ms']['max'])}|{o['silence_ms_gt_1000']}/{o['web_quiet_ms_gt_1000']}|{num(g['durations_ms'].get('retry',0))}/{num(base.get('sum_gap_ms'))}|")
            pages.append(f"|{ref}|{arm}|{s['main']}|{n}/{s['strict']['n']}|{pair(o['pcm_ms'])}|{pair(o['web_sustained_ms'])}|{pair(s['strict']['web_sustained_ms'])}|{pair(o['speech_to_sustained_ms'])}|{o['web_sustained_ms_gt_350']}|{s['with_tail']}|{rb['n']} · {num(rb['cer_pct'])}|")
        for arm,scopes in detail['pairs'].items():
            for key,label in [('eligible','同输入'),('strict_model','同识别、同回复且模型生成'),('any_local','涉及本地')]:
                s=scopes[key];pairs.append(f"|{name}|{next(iter(arms))} → {arm}|{label}|{s['n']}|{s['same_asr']}/{s['same_reply']}|{pair(s['web_sustained_ms'])}|{pair(s['web_underrun_ms'])}|{pair(s['web_end_ms'])}|")
    assert consumed==set(readpaths),('unrelated readback',set(readpaths)-consumed)
    save(out/'results.json',allresults)
    text=[
        '# Orin NX 整机证据表','',
        '仅收录已通过来源与资源检查的批次。Ah 采用 A 网关、B 识别库，并调整了 LLM 容量和 TTS 桶。空值用 — 表示。时间单位为毫秒，双值默认表示 P50/P95。','',
        ' · '.join(intro),'','## 用户首响','',
        '从输入最后一帧开始计时，末音校正另加源文件尾静音。按实收到包时间和波形重建网页排播，未实测声卡、扬声器或麦克风延迟。',
        '可观测组允许有声但答错或缺句。严格组还检查端点、分句和历史完整性。排除预热轮。回读使用同系 ASR，字错率仅用于筛查。','',
        '|场景|版本|计分轮|可观测/严格|首包|连续出声|严格连续出声|末音校正|超过 350|有截尾|回读数 · CER %|',
        '|---|---|---|---|---|---|---|---|---|---|---|',*pages,'',
        '## 连贯性','',
        '仅统计可观测轮。缺包等待与生成音频内静音分开计算。重试边界与断音重合只说明时间关联。','',
        '|场景|版本|样本|有断流|单次超过 300|每轮累计断流|最大单次断流|原音/网页静音超 1 秒的轮数|重试边界/全部断流时长|',
        '|---|---|---|---|---|---|---|---|---|',*gaps,'',
        '## 同输入配对','',
        '差值为后者减前者，按每对差值计算分位数。模型子组要求识别、回复、记录的对话历史均相同且两端均走模型。涉及本地答复的配对另列。' if pairs else '无可比较样本。','',
        '|场景|版本|条件|对数|同识别/同回复|连续出声差|断流差|播完差|',
        '|---|---|---|---|---|---|---|---|',*pairs,'',
        '## 交互与恢复','',
        '|场景|版本|通过/收到|漏切/正例|误切/反例|切断延迟|过期包|后续成功/收到|失败项|',
        '|---|---|---|---|---|---|---|---|---|',*probe,'',
        '## 批次安全与功率','',
        '功率仅取探针阶段，包含发音频、推理和温控等待，排除加载。分批重启与持续热机须分开解释。有效轮与通过轮采用各场景原始判据。','',
        '|场景|版本|有效/计划|通过|最低可用 MiB|最高温 °C|最大新增交换 MiB|平均/峰值 W|',
        '|---|---|---|---|---|---|---|---|',*health,'']
    (out/'index.md').write_text('\n'.join(text))
    scripts=[P(__file__),*(P(m.__file__) for m in (replay,exp,cmp,matched,voice_readback,readback,listen_playback,cmp.listening14))]
    save(out/'sha256.json',{str(f):sha(f) for f in [*scripts,*sorted(out.rglob('*'))] if f.is_file()})

catalog={r['id']:r for r in cmp.LOAD(cmp.CAT)};plans,_=cmp.vr.selections(catalog);plans['meeting']=[r['id'] for r in cmp.cases()]
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('config',type=P);p.add_argument('--out',required=True,type=P);p.add_argument('--audio',action='store_true');a=p.parse_args();main(a.out,a.config,a.audio)
