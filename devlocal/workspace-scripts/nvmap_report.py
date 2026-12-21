#!/usr/bin/env python3
"""Report per-pid nvmap usage (total MiB, handle count, >10 MiB histogram)."""
import subprocess
import sys

def read(pid):
    out = subprocess.check_output(
        ["sudo", "cat", f"/sys/kernel/debug/nvmap/handles_by_pid/{pid}"],
        text=True,
    )
    rows = []
    for line in out.splitlines():
        if not line or line.startswith("header") or line.startswith("base"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        rows.append(int(parts[1]))
    return rows

def main():
    pid = sys.argv[1]
    sizes = read(pid)
    total = sum(sizes)
    print(f"pid              : {pid}")
    print(f"handles          : {len(sizes)}")
    print(f"total bytes      : {total}")
    print(f"total MiB        : {total / 1048576:.2f}")
    buckets = {}
    for s in sizes:
        if s >= 10 * 1048576:
            buckets[s] = buckets.get(s, 0) + 1
    print(f"--- histogram (>10 MiB), {len(buckets)} distinct sizes ---")
    print(f"{'MiB':>10}  {'count':>5}  {'subtotal MiB':>12}")
    for s in sorted(buckets, reverse=True):
        c = buckets[s]
        print(f"{s / 1048576:10.4f}  {c:5d}  {s * c / 1048576:12.2f}")
    small = sum(s for s in sizes if s < 10 * 1048576)
    small_n = sum(1 for s in sizes if s < 10 * 1048576)
    print(f"{'<10':>10}  {small_n:5d}  {small / 1048576:12.2f}")

if __name__ == "__main__":
    main()
