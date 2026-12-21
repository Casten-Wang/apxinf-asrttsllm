#!/usr/bin/env python3
"""Build a verified full-5-scene snapshot for one new candidate arm plus Ah/B/F32 references."""
import argparse, sys
from pathlib import Path as P
sys.dont_write_bytecode = True
ROOT = P(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from integration32 import snapshot as s

p = argparse.ArgumentParser()
p.add_argument('--arm', required=True)
p.add_argument('--prefix', required=True)
p.add_argument('--meeting', required=True)
p.add_argument('--fit', required=True)
p.add_argument('--readback', required=True)
p.add_argument('--out', required=True, type=P)
a = p.parse_args()
s.matrix.FIT[a.arm] = a.fit
scenarios = {
    'common':   {'Ah': 'hybrid16',    'B': 'warm14B',    'F32': 'cycle32', a.arm: a.prefix},
    'turns':    {'Ah': 'hybrid16',    'B': 'warm18B',    'F32': 'cycle32', a.arm: a.prefix},
    'hard':     {'Ah': 'hybrid16',    'B': 'warm14B',    'F32': 'cycle32', a.arm: a.prefix},
    'controls': {'Ah': 'hybrid16',    'B': 'warm18B',    'F32': 'cycle32', a.arm: a.prefix},
    'meeting':  {'Ah': 'meeting16Ah', 'B': 'meeting14B', 'F32': 'meeting32F', a.arm: a.meeting},
}
s.snapshot(a.out, scenarios, ['rb27B', 'rb18BC', 'rb32F', a.readback], False)
print('built', a.out)
