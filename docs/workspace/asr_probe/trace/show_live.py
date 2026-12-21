#!/usr/bin/env python3
"""Render the per-stage LIVE block histogram produced by cm6.c."""
import sys

PATH = sys.argv[1] if len(sys.argv) > 1 else "live1.txt"
ORDER = ["0_import", "1_import_policy", "2_from_pretrained", "3_warm_1s",
         "4_second_1s", "5_thirty_sec", "6_back_to_1s"]

stages, totals, cur = {}, {}, None
for line in open(PATH, errors="replace"):
    line = line.rstrip("\n")
    if line.startswith("### MARK"):
        f = line.split()
        cur = f[2]
        stages[cur] = {}
        h = dict(t.split("=", 1) for t in f[3:] if "=" in t)
        totals[cur] = (int(h["live"]), float(h["bytes"]), float(h["peak"]))
        continue
    if line.startswith("H ") and cur:
        f = line.split()
        stages[cur][int(f[2])] = stages[cur].get(int(f[2]), 0) + int(f[1])

order = [k for k in ORDER if k in stages]
allb = sorted(set().union(*[set(v) for v in stages.values()]) if stages else [])

print(f"{'bytes':>12} {'MiB':>10}" + "".join(f"{k[:11]:>12}" for k in order))
for b in sorted(allb, reverse=True):
    row = [stages[k].get(b, 0) for k in order]
    if not sum(row):
        continue
    print(f"{b:>12} {b/1048576:>10.4f}" + "".join(f"{c:>12}" for c in row))

print()
print(f"{'handles':>12} {'':>10}" + "".join(f"{totals[k][0]:>12}" for k in order))
print(f"{'live MiB':>12} {'':>10}" + "".join(f"{totals[k][1]:>12.2f}" for k in order))
print(f"{'peak MiB':>12} {'':>10}" + "".join(f"{totals[k][2]:>12.2f}" for k in order))
