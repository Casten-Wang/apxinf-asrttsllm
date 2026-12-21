import importlib.util
import subprocess

spec = importlib.util.spec_from_file_location("a8", "/tmp/asr_diag/attribute8.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

blocks, events = m.load("live8.txt")
res = m.make_resolver(m.build_index(blocks))

pcs = sorted({pc for st, size, pc, who in events})
out = subprocess.run(["addr2line", "-f", "-C", "-e", m.SO] + [hex(p) for p in pcs],
                     capture_output=True, text=True).stdout.splitlines()
syms = {p: out[2 * i] for i, p in enumerate(pcs)}

for target in (1397760, 5591040, 1605632, 1671168, 1920000, 1597440, 1835008, 1728000):
    agg = {}
    for st, size, pc, who in events:
        if size != target:
            continue
        k = (st, syms.get(pc, "?")[:60])
        agg[k] = agg.get(k, 0) + 1
    print("\n=== %d  (%.4f MiB) ===" % (target, target / 1048576.0))
    for (st, fn), c in sorted(agg.items()):
        print("  %-22s %3d x  %s" % (st, c, fn))
