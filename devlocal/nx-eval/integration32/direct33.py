"""Merge immutable direct TTS batches without changing previous report generators."""
from pathlib import Path as P
import sys,json,shlex,argparse
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
import direct18 as original
from direct18 import load,sha,summary,summarize,dist,pair,pct,a,patch

def validate_readback(d,files):
    inv=load(d/'invocation.json');cmd,=inv['commands'];args=shlex.split(cmd)
    assert (inv['arm'],inv['parts'])==('B','asr') and args[0]=='readback/readback.py'
    assert len(args)%2==1 and args[1::2]==['--tts']*(len(args)//2)
    s=summarize(d);assert s['exit_ok'] and not s['safety_stop'] and s['peak_C']<84 and s['min_available_MiB']>7500 and s['extra_swap_MiB']<32
    log=P(d.name+'.log');assert "reaped ['asr', 'probe']" in log.read_text()
    base=P('runs/fitB03');env=load(d/'env.json');key=env['ASR_SO_DIR']+'/apxinf_py.so'
    for k in ['ASR_SO_DIR','ASR_MODEL_DIR','ASR_TOKENIZER_DIR']:assert load(base/'env.json')[k]==env[k]
    assert load(d/'sha.json')[key]==load(base/'sha.json')[key]
    assert load(d/'readback_summary.json')['script_sha256']==sha(P(a.decoder.__file__))
    files.update([log,base/'env.json',base/'sha.json',*[p for p in d.iterdir() if p.is_file()]])
    return [P(p) for p in args[2::2]]

def collect(folder,index,files):
    arm=load(folder/'invocation.json')['arm']
    if folder==P('runs','hold08'+arm):return arm,original.collect(arm,index,files)
    assert folder==P('runs','hold33F32') and arm=='F32'
    import subprocess
    subprocess.run(['bash','integration32/models33.sh','direct','verify'],check=True)
    files.update([P('integration32/models33.sh'),P(folder.name+'.log'),*[p for p in folder.iterdir() if p.is_file()]])
    with patch.dict(sys.modules,readback_report=a.rb):report=a.heldout.audit(folder,[])
    assert report['overall']['captured']==report['attempts']==48
    rows=report['rows'];raw=load(folder/'results.json')['rows']
    for r,item in zip(rows,raw):
        assert r['valid'] and r['key']==item['key'] and r['sha256']==item['sha256']
        pcm=P(r['pcm']);files.add(pcm);x,metrics=a.validate(pcm,item)
        r.update(metrics);r['silent']=not r['active5_ms'];r['eligible']=bool(r['complete'] is True and r['active10_ms']>=100 and r['web_sustained_ms'] is not None)
        a.attach(r,index,x)
    env=load(folder/'env.json');lib=env['TTS_LIB_DIR']+'/apxinf_py.so'
    return arm,dict(rows=rows,health=summarize(folder),library=load(folder/'sha.json')[lib],model=env['TTS_MODEL_DIR'],voice=env['TTS_VOICEPACK'])

def audit(paths):
    assert __debug__
    files={P(__file__),*[P(m.__file__) for m in (original,a,a.rb,a.decoder,a.heldout,a.tts_probe)]}
    folders=[f for d in paths for f in validate_readback(d,files)]
    notes=[];idx=a.rb.readbacks(paths,notes);assert not notes and len(set(folders))==len(folders)
    assert {k for k,t in idx}=={d.name for d in folders} and len(idx)==48*len(folders) and all(len(v)==1 for v in idx.values())
    groups=dict(collect(f,idx,files) for f in sorted(folders));assert len(groups)==len(folders) and len({(x['model'],x['voice']) for x in groups.values()})==1
    md=['# 同文单次合成','', '每版各 48 句。首包统计全部请求。持续首声、加权 RTF 和长断流只统计正常完成、有至少 100 ms 活动且能持续出声的句子。首声从文本发出算起，用分包时间重建，初次和断供后加 20 ms。双值为中位数 / P95，单位 ms。B 识别器回读仅用于筛查，静音按删除计。T23 单列为开发配置。','', '|版本|可用|未完成 / 未知|无活动|首包|持续首声|RTF|断流超过 300 ms|回读成功|字面 / 预定读法 CER|','|---|---|---|---|---|---|---|---|---|---|']
    for k,g in groups.items():
        s=g['summary']=summary(g['rows']);assert s['n']==48 and s['rb_ok']==48
        md.append(f"|{k}|{s['active_complete']}|{s['incomplete']} / {s['unknown']}|{s['silent']}|{pair(s['first'])}|{pair(s['onset'])}|{s['rtf']}|{s['gaps']}|{s['rb_ok']}|{pct(s['literal']['full_cer'])} / {pct(s['spoken']['full_cer'])}|")
    pairs={};md+=['','逐句差为后者减前者。时间只算两端均可用的同一句，波形与可用性变化使用全部输入。','','|配对|句数|持续首声差|总耗时差|波形相同|新增失败|新增可用|','|---|---|---|---|---|---|---|']
    for left,right in a.combinations(groups,2):
        both=list(zip(groups[left]['rows'],groups[right]['rows']));assert len(both)==48 and all(x['key']==y['key'] and x['text']==y['text'] for x,y in both)
        ok=[(x,y) for x,y in both if x['eligible'] and y['eligible']];key=left+' → '+right
        p=pairs[key]=dict(n=len(ok),same_pcm=sum(x['sha256']==y['sha256'] for x,y in both),lost=[x['key'] for x,y in both if x['eligible'] and not y['eligible']],gained=[x['key'] for x,y in both if y['eligible'] and not x['eligible']],**{k:dist(y[k]-x[k] for x,y in ok) for k in ('web_sustained_ms','total_ms','rtf')})
        md.append(f"|{key}|{p['n']}|{pair(p['web_sustained_ms'])}|{pair(p['total_ms'])}|{p['same_pcm']}|{len(p['lost'])}|{len(p['gained'])}|")
    return dict(groups=groups,pairs=pairs),md,files

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('out',type=P,nargs='?');args=p.parse_args();out=args.out
    result,md,files=audit([P('runs/rbhold08')]+([P('runs/rbhold33')] if out else []))
    old=load(P('reports/direct28/details.json'))
    for k,g in old['groups'].items():assert g['summary']==result['groups'][k]['summary']
    for k,v in old['pairs'].items():assert v==result['pairs'][k]
    if out:
        out.mkdir(exist_ok=False);(out/'details.json').write_text(json.dumps(result,ensure_ascii=False,allow_nan=False,indent=1));(out/'report.md').write_text('\n'.join(md)+'\n')
        files.update(out.iterdir());(out/'checksums.json').write_text(json.dumps({str(f):sha(f) for f in sorted(files)},indent=1))
    print('\n'.join(md))
