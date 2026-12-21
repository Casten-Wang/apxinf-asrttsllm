#!/usr/bin/env python3
"""Attribute live8.txt allocations (cm8.c format) to module+symbol.

Format:
  ### MARK <stage> live=N bytes=X MiB peak=Y MiB
  ### MAPS / <maps lines> / ### ENDMAPS
  A <id> <bytes> <MiB> <callerpc-hex> <who>
"""
import bisect
import re
import subprocess
import sys

SO = "/home/wwxq/.nx16g/asr06cb/apxinf_py.so"
TRACE = sys.argv[1] if len(sys.argv) > 1 else "live8.txt"

MAP_RE = re.compile(
    r"^([0-9a-f]+)-([0-9a-f]+)\s+(\S+)\s+([0-9a-f]+)\s+(\S+)\s+(\d+)\s*(.*)$")


def load(path):
    blocks, cur, inmaps = [], [], False
    events, stage = [], "(pre)"
    for line in open(path, errors="replace"):
        line = line.rstrip("\n")
        if line.startswith("### MAPS"):
            inmaps, cur = True, []
            continue
        if line.startswith("### ENDMAPS"):
            inmaps = False
            blocks.append(cur)
            continue
        if inmaps:
            cur.append(line)
            continue
        if line.startswith("### MARK"):
            stage = line.split()[2]
            continue
        if line.startswith("A "):
            f = line.split()
            events.append((stage, int(f[2]), int(f[4], 16), f[5] if len(f) > 5 else "?"))
    return blocks, events


def build_index(blocks):
    ranges = []
    seen = set()
    for b in blocks:
        for l in b:
            m = MAP_RE.match(l)
            if not m:
                continue
            s, e = int(m.group(1), 16), int(m.group(2), 16)
            off = int(m.group(4), 16)
            name = m.group(7).strip() or "[anon]"
            key = (s, e, off, name)
            if key in seen:
                continue
            seen.add(key)
            ranges.append((s, e, off, name))
    ranges.sort()
    return ranges


def make_resolver(ranges):
    starts = [r[0] for r in ranges]

    def resolve(pc):
        i = bisect.bisect_right(starts, pc) - 1
        # walk back a bounded number of ranges (maps has gaps)
        for j in range(i, max(-1, i - 40), -1):
            s, e, off, name = ranges[j]
            if s <= pc < e:
                return name, pc - s + off
        return "?", 0
    return resolve


def main():
    blocks, events = load(TRACE)
    ranges = build_index(blocks)
    resolve = make_resolver(ranges)
    print("maps ranges: %d   alloc events: %d" % (len(ranges), len(events)))

    addrs = {pc for _, _, pc, _ in events}
    res = {a: resolve(a) for a in addrs}
    base = SO.rsplit("/", 1)[-1]
    rels = sorted({r for m, r in res.values() if m.split("/")[-1] == base})
    syms = {}
    if rels:
        out = subprocess.run(["addr2line", "-f", "-C", "-e", SO] + [hex(r) for r in rels],
                             capture_output=True, text=True).stdout.splitlines()
        for i, r in enumerate(rels):
            syms[r] = out[2 * i] if 2 * i < len(out) else "?"

    per = {}
    for st, size, pc, who in events:
        m, rel = res[pc]
        fn = syms.get(rel, "") if m == SO.rsplit("/", 1)[-1] else ""
        per.setdefault(st, []).append((size, m, fn, who))

    for st, rows in per.items():
        print("\n=== stage %s: %d allocs, sum %.2f MiB"
              % (st, len(rows), sum(r[0] for r in rows) / 1048576.0))
        agg = {}
        for size, m, fn, who in rows:
            agg[(size, m, fn, who)] = agg.get((size, m, fn, who), 0) + 1
        for (size, m, fn, who), c in sorted(agg.items(), key=lambda x: -x[0][0]):
            print("  %4d x %9.4f MiB  %-14s %-58s %s"
                  % (c, size / 1048576.0, who, m.split("/")[-1][:58], fn[:70]))


if __name__ == "__main__":
    main()
