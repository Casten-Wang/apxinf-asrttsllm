#!/usr/bin/env python3
"""Attribute every traced cudaMalloc (>= a size floor) to a stage and a symbol.

Reads the trace produced by cm5.c:
  ### MAPS / <maps lines> / ### ENDMAPS     (repeated, one block per apx_mark)
  ### MARK <stage>
  A <id> <bytes> <MiB> <pc0> <pc1> <pc2> <pc3>

Mapping blocks are unioned so a PC recorded before a later dlopen still
resolves; symbolization is offline via addr2line.
"""
import bisect
import os
import re
import subprocess
import sys

SO = "/home/wwxq/.nx16g/asr06cb/apxinf_py.so"
TRACE = sys.argv[1] if len(sys.argv) > 1 else "trace8.txt"

MAP_RE = re.compile(
    r"^([0-9a-f]+)-([0-9a-f]+)\s+(\S+)\s+([0-9a-f]+)\s+(\S+)\s+(\d+)\s*(.*)$")


def load(path):
    maps = []          # list of list[(start,end,offset,path)]
    mods = []
    inmaps = False
    events = []
    with open(path, "r", errors="replace") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if line.startswith("### MAPS"):
                inmaps, mods = True, []
                continue
            if line.startswith("### ENDMAPS"):
                inmaps = False
                mods.sort()
                maps.append(mods)
                continue
            if inmaps:
                m = MAP_RE.match(line)
                if m:
                    s, e, perm, off, dev, ino, p = m.groups()
                    if "x" in perm:
                        mods.append((int(s, 16), int(e, 16), int(off, 16),
                                     os.path.basename(p.strip())))
                continue
            if line.startswith("### MARK"):
                events.append(("MARK", line.split(None, 2)[2], None))
                continue
            if line.startswith("A "):
                f = line.split()
                events.append(("A", int(f[2]),
                               [int(x, 16) for x in f[4:8] if x != "0"]))
    return maps, events


def build_index(maps):
    """Union of executable module ranges: list of (start, end, off, name),
    sorted by start, narrowed so overlapping dlopens resolve to the closest
    enclosing range."""
    merged = {}
    for mods in maps:
        for s, e, off, name in mods:
            merged.setdefault((s, e, name), off)
    out = [(s, e, off, name) for (s, e, name), off in merged.items()]
    out.sort()
    return out


def make_resolver(idx):
    starts = [m[0] for m in idx]

    def resolve(pc):
        i = bisect.bisect_right(starts, pc) - 1
        while i >= 0:
            s, e, off, name = idx[i]
            if s <= pc < e:
                return (name, off + (pc - s))
            i -= 1
        return ("?", 0)

    return resolve


def main():
    maps, events = load(TRACE)
    idx = build_index(maps)
    resolve = make_resolver(idx)

    # group by stage
    stage = "(pre)"
    per, addrs = {}, set()
    for kind, val, pcs in events:
        if kind == "MARK":
            stage = val
            continue
        per.setdefault(stage, []).append((val, pcs))
        addrs.update(pcs)

    res = {a: resolve(a) for a in addrs}
    rels = sorted({r for m, r in res.values() if m == "apxinf_py.so"})
    syms = {}
    if rels:
        out = subprocess.run(
            ["addr2line", "-f", "-C", "-e", SO] + [hex(r) for r in rels],
            capture_output=True, text=True).stdout.splitlines()
        for i, r in enumerate(rels):
            syms[r] = out[2 * i] if 2 * i < len(out) else "?"

    for st, rows in per.items():
        total = sum(s for s, _ in rows)
        print(f"\n=== stage {st}: {len(rows)} allocs >= floor, "
              f"sum {total / 1048576:.2f} MiB")
        agg = {}
        for size, pcs in rows:
            m, rel = res[pcs[0]] if pcs else ("?", 0)
            fn = syms.get(rel, "") if m == "apxinf_py.so" else ""
            agg[(size, m, fn)] = agg.get((size, m, fn), 0) + 1
        for (size, m, fn), c in sorted(agg.items(), key=lambda x: -x[0][0]):
            print(f"  {c:4d} x {size / 1048576:9.4f} MiB  {m:16s} {fn[:110]}")


if __name__ == "__main__":
    main()
