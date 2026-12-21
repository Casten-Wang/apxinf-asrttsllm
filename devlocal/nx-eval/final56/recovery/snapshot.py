"""Offline only. From nx-eval use python3 -B final56/recovery/snapshot.py recovery56Raw."""
import json, sys
from pathlib import Path as P
ROOT = P(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import matrix17 as matrix
from final54.follow import run as follow
from final55.successors import main as playback


def run(name):
    if not __debug__ or P.cwd()!=ROOT or not name.isalnum() or not name.startswith('recovery56'):
        raise ValueError('Use a fresh recovery56... name from nx-eval with assertions enabled')
    raw=P('reports', name)
    plan=P('final56/recovery/plan.json')
    arms=json.loads(plan.read_bytes())['scenarios']['recovery']
    matrix.FIT.update({k:'fit'+k for k in arms if k!='B'})
    matrix.main(raw,plan,False)
    files=[plan,P(__file__),*sorted(raw.rglob('*'))]
    matrix.save(raw/'proof.json',{str(p.relative_to(ROOT) if p.is_absolute() else p):matrix.sha(p) for p in files if p.is_file()})
    follow(raw,raw.with_name(name+'Follow'))
    playback(raw,raw.with_name(name+'Overlap'))

if __name__=='__main__':run(sys.argv[1])
