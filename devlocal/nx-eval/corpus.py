import json,hashlib,os
from pathlib import Path as P
import numpy as np,soundfile as sf
runs=P.home()/'apxopt/results/nx_system/final_v2/runs'
clean=runs/'20261217T114313Z_suite2/work/wavs'
mt=runs/'20261218T033045Z_mt_s1/work'
deg=runs/'20261218T050326Z_degraded/work'
def load(f):
    x,s=sf.read(f,dtype='float32'); x=x.mean(1) if x.ndim>1 else x
    if s!=16000:x=np.interp(np.arange(round(len(x)*16000/s))*s/16000,np.arange(len(x)),x)
    return np.clip(np.rint(x*32768),-32768,32767).astype('<i2')
def catalog():
    cases=[]
    def add(kind,name,path,ref='',**extra):
        raw=load(path); cases.append(dict(group=kind,id=name,path=str(path),ref=ref,sha256=hashlib.sha256(raw.tobytes()).hexdigest(),sec=len(raw)/16000,**extra))
    for x in json.loads((clean/'manifest.json').read_text())['entries']:
        add('base',x['name'][:-4],clean/x['name'],x['reference'],category=x['category'])
    for x in json.loads((mt/'multiturn_manifest.json').read_text())['scenarios']:
        add(x['scenario'],x['name'],mt/x['wav'],x['reference_text'],expect=x['expect_all_alias_groups'],exclude=x['forbid_alias_groups'],keywords=x['expected_keywords'])
    for x in json.loads((deg/'degraded_manifest.json').read_text())['matrix']:
        if x['kind']=='degraded':add('degraded',x['case_id'],deg/x['wav_rel_dir']/x['wav'],x['reference_text'],category=x['category'])
    for f in sorted((deg/'barge_wavs').glob('*.wav')):
        if f.stem!='f_context':add('interrupt',f.stem,f)
    add('interrupt','echo',deg/'barge_wavs/p_stop.wav')
    if P('asr/manifest.jsonl').exists():
        for line in P('asr/manifest.jsonl').read_text().splitlines():
            x=json.loads(line);add(x['split'],x['id'],P('asr')/x['wav'],x['text'],speaker=x['speaker'],condition=x['condition'])
    assert len(set(x['id'] for x in cases))==len(cases)
    return cases
if __name__=='__main__':
    import collections
    cases=catalog();print(collections.Counter(x['group'] for x in cases));P('catalog.json').write_text(json.dumps(cases,ensure_ascii=False,indent=1));print([x['id'] for x in cases if x['group']=='degraded'][48:]);print(cases[27])
