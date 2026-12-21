import importlib.util
import subprocess
import sys

spec = importlib.util.spec_from_file_location("a8", "/tmp/asr_diag/attribute8.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

blocks, events = m.load("live8.txt")
ranges = m.build_index(blocks)
res = m.make_resolver(ranges)
base = m.SO.rsplit("/", 1)[-1]

WANT = [5992448, 5990400, 3317760, 5591040, 5013504, 2797568, 2506752, 2097152,
        16777216, 207360000, 92160000, 53915648, 53913600, 23040000]

pcs = sorted({pc for st, size, pc, who in events if size in WANT})
syms = {}
out = subprocess.run(["addr2line", "-f", "-C", "-e", m.SO] + [hex(p) for p in pcs],
                     capture_output=True, text=True).stdout.splitlines()
for i, p in enumerate(pcs):
    syms[p] = out[2 * i] if 2 * i < len(out) else "?"

for target in WANT:
    print("\n=== %d  (%.4f MiB) ===" % (target, target / 1048576.0))
    agg = {}
    for st, size, pc, who in events:
        if size != target:
            continue
        key = (st, syms.get(pc, "?")[:80])
        agg[key] = agg.get(key, 0) + 1
    for (st, fn), c in sorted(agg.items()):
        print("  %-24s %3d x  %s" % (st, c, fn))
