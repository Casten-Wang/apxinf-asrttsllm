"""Guard, run and independently compare raw-layout ASR embedding lookup on NX."""
from pathlib import Path as P
import hashlib,json,subprocess,sys,statistics
from resources import summarize


def run(*args):subprocess.run(args,check=True)

def receipt(name):
    script={'buildASTied08':'build.sh','buildASTied12':'resume12.sh','buildASTied18':'single18.sh'}[name]
    folder=P('runs',name)
    command='asr/tied/'+script
    inv=json.loads((folder/'invocation.json').read_text())
    assert (inv['arm'],inv['parts'],inv['commands'])==('B','none',['build.py '+command])
    s=summarize(folder)
    assert s['exit_ok'] and not s['safety_stop'] and s['peak_C']<84 and s['extra_swap_MiB']<32 and s['min_available_MiB']>7500
    text=P(name+'.log').read_text()
    assert "reaped ['probe']" in text
    if name.endswith('18'):
        assert 'cargo_jobs=1 nvcc_parallelism=1' in text
        assert hashlib.sha256(P('asr/tied/deps12/sha256').read_bytes()).hexdigest()+'  /home/wwxq/apxopt/results/nx_eval_953de4/asr/tied/deps12/sha256' in text
        assert 'ASR_SO_DIR=/home/wwxq/apxopt/results/nx_eval_953de4/builds/asr_tied18/lib' in text
    if name.endswith(('12','18')):
        assert hashlib.sha256(P(command).read_bytes()).hexdigest()+'  /home/wwxq/apxopt/results/nx_eval_953de4/'+command in text
        for item in (('Cargo.lock','asr/tied/single18.sh') if name.endswith('18') else ('apxinf-unified/Cargo.lock','asr/tied/deps12/sha256')):
            assert any(item+': '+ok in text for ok in ('成功','OK'))
    return text

def audit(label,kind,build='buildASTied12'):
    root=P('runs',label); data=json.loads((root/'asr.json').read_text()); s=summarize(root)
    arm=('asr/tied/single18raw' if build.endswith('18') else 'asr/tied/raw')+kind
    cfg=json.loads((root/'env.json').read_text()); inv=json.loads((root/'invocation.json').read_text());so=cfg['ASR_SO_DIR']+'/apxinf_py.so'
    assert inv['arm']==arm and inv['parts']=='asr' and cfg['APXINF_ASR_TIED_EMBED']==kind and cfg['APXINF_ASR_PACKED_GEMV']=='off'
    sha=json.loads((root/'sha.json').read_text()); lib=sha[so];assert lib+'  '+so in receipt(build)
    for p in [arm+'.json','asr/footprint.py','asr/worker_eval.py','asr/manifest.jsonl']:
        assert sha[str(P(so).parents[3]/p)]==hashlib.sha256(P(p).read_bytes()).hexdigest()
    text=(root/'asr.log').read_text(errors='replace')
    assert ('ASR tied embedding verified, packed=false' in text)==(kind=='1') and 'verified, packed=true' not in text
    assert s['exit_ok'] and not s['safety_stop'] and s['peak_C']<84 and s['min_available_MiB']>7500 and s['extra_swap_MiB']<32
    assert "reaped ['asr', 'probe']" in P(label+'.log').read_text()
    a=json.loads(P('runs/asrNativeFull/asr.json').read_text());ref={r['id']:r for r in a['items']}
    assert data['complete'] and data['manifest_sha256']==a['manifest_sha256'] and data['config']['mode']=='raw16'
    rows=data['items']; assert len(rows)==(8 if 'Test' in label else 448)
    m=list(map(json.loads,(root/'footprint.jsonl').read_text().splitlines()))
    assert [x['clip'] for x in m]==['loaded']+[x['id'] for x in data['warmups']+rows]
    changes=[r['id'] for r in rows if not r['ok'] or any(r[k]!=ref[r['id']][k] for k in ('text','valid_tokens','stopped_reason','edits','sha256','ref'))]
    print(label,len(rows),'diff vs ASn',len(changes),'start',s['ready'],'avail loaded/final',m[0]['MemAvailable']/1024,m[-1]['MemAvailable']/1024,'ASR P50',statistics.median(r['asr_ms'] for r in rows),flush=True)
    assert not changes,changes[:8]
    return lib,{k:v for k,v in cfg.items() if k not in ('LLM_PID_FILE','RUN_DIR','APXINF_ASR_TIED_EMBED')}

if __name__=='__main__':
    assert __debug__
    build=sys.argv[1] if len(sys.argv)>1 else 'buildASTied12'
    receipt(build)
    sign=None
    suffix='18' if build.endswith('18') else '08'
    config='asr/tied/single18raw' if suffix=='18' else 'asr/tied/raw'
    for label,kind in [('tiedTest','1'),('tiedOff','0'),('tiedOn','1')]:
        name=label+suffix
        cmd='asr/footprint.py --split all --mode raw16 '+('--limit 4 --rounds 2 ' if 'Test' in name else '')+'--out runs/'+name+'/asr.json'
        if not P('runs',name).exists():run('./bench.sh',config+kind,name,'asr',cmd)
        assert json.loads(P('runs',name,'invocation.json').read_text())['commands']==[cmd]
        check=audit(name,kind,build)
        if sign is not None:assert check==sign
        sign=check
    run(sys.executable,'-B','asr/compare.py','--strict','--out','reports/tied'+suffix,'ASn=runs/asrNativeFull/asr.json',f'off=runs/tiedOff{suffix}/asr.json',f'on=runs/tiedOn{suffix}/asr.json')
