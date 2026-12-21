"""Additional, separately labelled interruption variants. No remote execution."""
from pathlib import Path as P
import sys
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from integration32 import snapshot as s
from integration38 import overlap

def run(name,arms):
    assert __debug__ and len(arms)==len(set(arms)) and 'F32' in arms
    s.matrix.FIT['F39']='fitF39';cfg={}
    for scene in ('barge','recovery'):
        s.plans[scene]['F39']='hint39'
        cfg[scene]={arm:s.plans[scene][arm] for arm in arms}
        for prefix in cfg[scene].values():assert (P('runs')/(prefix+'-'+scene)/'invocation.json').is_file()
    root=P('reports',name);s.snapshot(root,cfg,[],False);overlap.main(root,P('reports',name+'Overlap'))
if __name__=='__main__':run(sys.argv[1],sys.argv[2:])
