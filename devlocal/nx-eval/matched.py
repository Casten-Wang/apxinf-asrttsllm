"""Alternate configurations by batch. Preserve every failed row and fail closed on unsafe resources."""
from pathlib import Path as P
import argparse,hashlib,json,re,subprocess,sys
from admission import admit
from resources import summarize
import shards,voice_report

def batches(parts):
    catalog=json.loads(P('catalog.json').read_text());plans,expand=voice_report.selections({r['id']:r for r in catalog})
    for part in parts:
        if part in voice_report.SHARDED:
            groups=shards.plan(part)
            assert sum(groups,[])==plans[part]
            for i,g in enumerate(groups,1):yield part,f'{part}-{i:02d}','voice.py '+' '.join(g),len(g)
        else:
            cmd=part+'.py' if part in ('wire','recovery') else ('voice.py interrupt' if part=='barge' else 'voice.py '+' '.join(plans[part]))
            yield part,part,cmd,len(plans[part])

def validate_rows(cmd,rows,catalog):
    kind=cmd.split('.')[0]
    _,expand=voice_report.selections(catalog)
    expected=voice_report.single_plan([cmd],kind,expand)
    actual=[r['case'] if kind=='wire' else ('eos:' if r.get('eos') else '')+r['id'] for r in rows]
    if not expected or actual!=expected:
        raise ValueError((cmd,'wrong order, case or EOS',actual))
    if kind=='voice' and len({r['tag'] for r in rows})!=len(rows):
        raise ValueError('duplicate WAV tag')
    for r in rows:
        if kind=='voice':
            src=catalog[r['id']]
            assert all(r[k]==src[k] for k in ('group','sha256','ref','path')) and type(r['eos']) is bool
            if 'inject_sha256' in r:
                assert r['source_sha256']==catalog['w04_story']['sha256']
                if r['id']!='echo':assert r['inject_sha256']==src['sha256']
        elif kind=='wire':
            source=None if r['case']=='silence' else ('w04_story' if r['case']=='reset_active' else 'n02_short_command')
            assert r['source']==source
            assert r['input_sha256']==(catalog[source]['sha256'] if source else hashlib.sha256(bytes(512*80)).hexdigest())
        elif kind=='recovery':
            for k in ('w04_story','w00_weather',r['id']):
                if k!='echo':assert r['input_hashes'][k]==catalog[k]['sha256']
            # A failed session may end before injection. Preserve that outcome.
            h=r['input_hashes']; name=f"recovery_{r['id']}_inject.wav"
            if 'injection' in h or 'inject_end_ms' in r:
                assert re.fullmatch('[0-9a-f]{64}',h.get('injection',''))
                if r['id']!='echo':assert h['injection']==h[r['id']]
                assert r.get('files',{}).get(name)==h['injection']
    return len(rows)

def verify_merge(prefix,part):
    merged=P('reports/shards',prefix+'-'+part)
    manifest=json.loads((merged/'sources.json').read_text())
    labels=[f'{prefix}-{part}-{i:02d}' for i in range(1,len(shards.plan(part))+1)]
    assert [x['label'] for x in manifest]==labels
    expected=[]
    for item in manifest:
        src=P('runs',item['label'],'voice.jsonl');raw=src.read_bytes()
        assert hashlib.sha256(raw).hexdigest()==item['voice_sha256']
        for row in map(json.loads,raw.splitlines()):
            expected.append(dict(row,shard=item['label']))
            if row.get('timeline'):
                wav=row['tag']+'.wav'
                assert (merged/wav).samefile(src.parent/wav)
    assert expected==list(map(json.loads,(merged/'voice.jsonl').read_text().splitlines()))

def identity(directory,arm):
    cfg=json.loads((directory/'env.json').read_text());sha=json.loads((directory/'sha.json').read_text())
    for k in ('LLM_PID_FILE','RUN_DIR'):cfg.pop(k)
    paths=[cfg['LLM_BIN'],cfg['ASR_SO_DIR']+'/apxinf_py.so',cfg['TTS_LIB_DIR']+'/apxinf_py.so']
    # Compare the actual root client by path. paced14/voice.py is a separately
    # attested wrapper that may have been staged after a baseline run.
    root=P(json.loads((directory/'invocation.json').read_text())['app']).parents[1]
    required={str(root/n) for n in ('voice.py','catalog.json','corpus.py','B.env','guard.py','wire.py','recovery.py')}
    if P(arm+'.json').is_file():required.add(str(root/(arm+'.json')))
    assert required<=sha.keys(),required-sha.keys()
    files={k:v for k,v in sha.items() if '/apps/' in k or k in paths or k in required}
    assert all(p in files for p in paths) and any('/gateway/session_orchestrator.py' in p for p in files)
    for k,v in files.items():
        if k in paths:continue
        p=P(k.split('/nx_eval_953de4/')[-1]); assert p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()==v,p
    return cfg,files

def main(a):
    assert __debug__ and len(set(a.parts))==len(a.parts)
    arms=[s.split(':') for s in a.arm]; assert len(set(s[1] for s in arms))==len(arms)
    catalog={x['id']:x for x in json.loads(P('catalog.json').read_text())}
    sig={}
    for arm,prefix,fit in arms:
        assert all(re.fullmatch(r'[a-zA-Z0-9_-]+',x) for x in (prefix,fit,arm))
        if a.execute:
            admit(arm,fit,['w00_weather','w03_fruits','n02_short_command']);sig[arm]=identity(P('runs',fit),arm)
    seq=list(batches(a.parts));total=0
    for n,(part,tail,cmd,count) in enumerate(seq):
        total+=count
        for arm,prefix,fit in (arms[::-1] if n%2 else arms):
            label=prefix+'-'+tail;root=P('runs',label);print(label,cmd,flush=True)
            if not a.execute:continue
            if not root.exists():
                if P(label+'.log').exists():raise ValueError('review previous attempt '+label)
                subprocess.run(['./bench.sh',arm,label,'all',cmd],check=True)
            inv=json.loads((root/'invocation.json').read_text());assert (inv['arm'],inv['parts'],inv['commands'])==(arm,'all',[cmd])
            assert sig[arm]==identity(root,arm),label
            stats=summarize(root);assert stats['exit_ok'] and not stats['safety_stop']
            assert "reaped ['llm', 'tts', 'asr', 'gw', 'probe']" in P(label+'.log').read_text()
            filename=cmd.split('.')[0]+'.jsonl';data=list(map(json.loads,(root/filename).read_text().splitlines()))
            assert validate_rows(cmd,data,catalog)==count,label
            print(label,len(data),stats['min_available_MiB'],stats['peak_C'],stats['extra_swap_MiB'],flush=True)
            if stats['peak_C']>=84 or stats['extra_swap_MiB']>=32 or stats['min_available_MiB']<=2400:raise ValueError('review before continuing '+label)
            if part in voice_report.SHARDED and (n+1==len(seq) or seq[n+1][0]!=part):
                if not P('reports/shards',prefix+'-'+part).exists():shards.execute(arm,prefix,part,True)
                verify_merge(prefix,part)
    print('per configuration',len(seq),'batches',total,'scheduled rows')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--arm',action='append',required=True,metavar='ARM:PREFIX:FIT');p.add_argument('--execute',action='store_true');p.add_argument('parts',nargs='+',choices=voice_report.PARTS+['extra']);main(p.parse_args())
