#!/usr/bin/env python3
"""Compare the interposer's view against the kernel's nvmap view, per size, to
detect allocation paths that bypassed the hooks."""
import collections
import sys

NV = sys.argv[1] if len(sys.argv) > 1 else "nv_warm.txt"
TR = sys.argv[2] if len(sys.argv) > 2 else "live3.txt"
FLOOR = int(sys.argv[3]) if len(sys.argv) > 3 else 1048576


def nvmap(p):
    c = collections.Counter()
    for line in open(p, errors="replace"):
        f = line.split()
        if len(f) >= 2 and f[0].isdigit() and f[1].isdigit():
            c[int(f[1])] += 1
    return c


def traced(p, floor):
    c = collections.Counter()
    for line in open(p, errors="replace"):
        if line.startswith("A "):
            f = line.split()
            if int(f[2]) >= floor:
                c[int(f[2])] += 1
    return c


n = nvmap(NV)
t = traced(TR, FLOOR)
print(f"{'bytes':>12} {'MiB':>10} {'nvmap':>6} {'traced':>7} {'delta':>6}")
missed = 0
for b in sorted(set(n) | set(t), reverse=True):
    if b < 4194304:
        continue
    d = n.get(b, 0) - t.get(b, 0)
    note = "" if d == 0 else "   <-- bypasses hooks"
    print(f"{b:>12} {b/1048576:>10.4f} {n.get(b,0):>6} {t.get(b,0):>7} {d:>+6}{note}")
    if d > 0:
        missed += d * b
print(f"\nun-hooked bytes (>=4 MiB blocks): {missed/1048576:.2f} MiB")
