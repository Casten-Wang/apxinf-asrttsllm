import re
import collections
import sys

PATH = sys.argv[1] if len(sys.argv) > 1 else "/tmp/asr_diag/g9.out"

stages = collections.OrderedDict()
cur = None
for line in open(PATH, errors="replace"):
    m = re.match(r"\[nvmap ([^\]]+)\s*\]\s+h=\s*(\d+)\s+([0-9.]+) MiB", line)
    if m:
        cur = m.group(1).strip()
        stages[cur] = [int(m.group(2)), float(m.group(3)), {}]
        continue
    m = re.match(r"\s+NVMAP\s+(\d+)\s+x\s+(\d+)\s+=\s+([0-9.]+) MiB", line)
    if m and cur:
        stages[cur][2][int(m.group(2))] = int(m.group(1))

names = ["3_warm1s", "5_30s_first", "7_back1s"]
print("stages:", list(stages))
for n in names:
    if n in stages:
        h, mib, _ = stages[n]
        print("  %-12s h=%3d  %.2f MiB" % (n, h, mib))


def diff(a, b, label):
    ha, ma, haa = stages[a]
    hb, mb, hbb = stages[b]
    print("\n=== %s : %s -> %s   (%+d handles, %+.2f MiB) ===" % (label, a, b, hb - ha, mb - ma))
    tot = 0.0
    rows = []
    for s in sorted(set(haa) | set(hbb), reverse=True):
        d = hbb.get(s, 0) - haa.get(s, 0)
        if d:
            rows.append((s, haa.get(s, 0), hbb.get(s, 0), d, s * d / 1048576.0))
            tot += s * d / 1048576.0
    for s, ca, cb, d, mib in rows:
        print("%12d %9.4f MiB  before=%3d after=%3d  d=%+4d  %+9.2f MiB"
              % (s, s / 1048576.0, ca, cb, d, mib))
    print("%30s total %+9.2f MiB" % ("", tot))


diff("3_warm1s", "5_30s_first", "grow to 30 s")
diff("5_30s_first", "6_30s_again", "repeat 30 s")
diff("6_30s_again", "7_back1s", "return to 1 s")
diff("3_warm1s", "7_back1s", "net residue after round trip")
