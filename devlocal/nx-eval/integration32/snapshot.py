"""Verify complete, explicitly named paired batches. No device I/O or source edits."""
import argparse,json,sys,hashlib
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
import matrix17 as matrix
from review31 import joint

matrix.FIT.update({a:'fit'+a for a in ('F32','N26v','C19','Ack211')})
plans={
 'common':dict(B='warm14B',Ah='hybrid16',C11='warm17C',F32='cycle32'),
 'meeting':dict(B='meeting14B',Ah='meeting16Ah',C11='meeting16C',F32='meeting32F'),
 'turns':dict(B='warm18B',Ah='hybrid16',C11='warm17C',F32='cycle32'),
 'hard':dict(B='warm14B',Ah='hybrid16',C11='warm17C',N26v='noise26',F32='cycle32'),
 'controls':dict(B='warm18B',Ah='hybrid16',C11='warm18C',N26v='noise26',F32='cycle32'),
 'barge':dict(B='warm18B',Ah='hybrid16',C11='warm16C',C19='short19',Ack211='ack21',F32='cycle32'),
 'wire':dict(B='refB',Ah='hybrid16',C11='matchC13',F32='cycle32'),
 'recovery':dict(B='refB',Ah='hybrid16',C11='matchC13',C19='short19',Ack211='ack21',F32='cycle32'),
 **{f'repeat-{i}':dict(B='repeat32B',F32='repeat32F') for i in (1,2,3)}}

def snapshot(out,scenarios,rb,audio):
    assert __debug__ and not out.exists() and out.parent==P('reports') and out.name.isalnum()
    config=out.parent/'evidence'/(out.name+'.json')
    assert all(len(g)>=2 for g in scenarios.values())
    matrix.save(config,dict(scenarios=scenarios,read=rb))
    matrix.main(out,config,audio)
    for p,h in json.loads((out/'sha256.json').read_text()).items():assert matrix.sha(P(p))==h,p
    folders=[out/k for k in scenarios if k not in matrix.SPECIAL]
    if folders:joint.main(folders,out/'joint')
    files=[P(__file__),P(joint.__file__),config,*sorted(out.rglob('*'))]
    matrix.save(out/'proof.json',{str(p):matrix.sha(p) for p in files if p.is_file()})

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out',type=P);parser.add_argument('sets',nargs='+',help='scenario=B,C11,...')
    parser.add_argument('--read',nargs='+',default=[]);parser.add_argument('--audio',action='store_true');args=parser.parse_args()
    config={}
    for item in args.sets:
        k,versions=item.split('=');arms=versions.split(','); assert k not in config and len(arms)==len(set(arms))
        config[k]={a:plans[k][a] for a in arms}
    snapshot(args.out,config,args.read,args.audio)
