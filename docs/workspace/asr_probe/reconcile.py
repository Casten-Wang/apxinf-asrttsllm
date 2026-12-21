#!/usr/bin/env python3
"""Reconcile the nvmap handle histograms against checkpoint weights + baseline.

Driver rounding rule (measured):
  <= 1 MiB -> exact, 4 KiB granularity
  1-2 MiB  -> rounded up to 2 MiB
  > 2 MiB  -> exact, 4 KiB granularity
"""
import json
import struct
import sys
from collections import Counter

MiB = 1048576
POS4K = 4096


def drv_round(n):
    if n <= MiB:
        return ((n + POS4K - 1) // POS4K) * POS4K
    if n <= 2 * MiB:
        return 2 * MiB
    return ((n + POS4K - 1) // POS4K) * POS4K


def weights_hist(path):
    with open(path, "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        h = json.loads(f.read(n))
    c = Counter()
    total = 0
    for k, v in h.items():
        if k == "__metadata__":
            continue
        b = v["data_offsets"][1] - v["data_offsets"][0]
        c[drv_round(b)] += 1
        total += drv_round(b)
    return c, total


def parse_nvmap(path):
    c = Counter()
    for line in open(path, errors="replace"):
        f = line.split()
        if len(f) >= 2 and f[0].isdigit() and f[1].isdigit():
            c[int(f[1])] += 1
    return c


def main():
    wpath = sys.argv[3] if len(sys.argv) > 3 else (
        "/home/wwxq/Projects/users/wangchaofan/models/"
        "Qwen3-ASR-0.6B-apxinf/weights.safetensors")
    w, wtotal = weights_hist(wpath)
    print(f"weights: {sum(w.values())} tensors, {wtotal/MiB:.2f} MiB "
          f"(driver-rounded)")

    base = parse_nvmap(sys.argv[1]) if len(sys.argv) > 1 else None
    warm = parse_nvmap(sys.argv[2]) if len(sys.argv) > 2 else None

    if base and warm:
        bt = sum(k * v for k, v in base.items())
        wt = sum(k * v for k, v in warm.items())
        print(f"\nbaseline @from_pretrained : {sum(base.values())} handles "
              f"{bt/MiB:.2f} MiB")
        print(f"steady   @warm(1 s)       : {sum(warm.values())} handles "
              f"{wt/MiB:.2f} MiB")
        print(f"delta                     : "
              f"{sum(warm.values())-sum(base.values())} handles "
              f"{(wt-bt)/MiB:.2f} MiB")
        print(f"weights                   : {wtotal/MiB:.2f} MiB")
        print(f"delta - weights (runtime) : {(wt-bt-wtotal)/MiB:.2f} MiB")

        print("\n--- residual after (baseline + weights) ---")
        keys = set(warm) | set(base) | set(w)
        rows = []
        for k in sorted(keys, reverse=True):
            resid = warm.get(k, 0) - base.get(k, 0) - w.get(k, 0)
            if resid:
                rows.append((k, resid))
        for k, c in rows:
            print(f"  {c:>+5} x {k:>10} ({k/MiB:8.4f} MiB) = {c*k/MiB:+9.2f} MiB")
        print(f"  total residual = {sum(k*c for k, c in rows)/MiB:+.2f} MiB")


if __name__ == "__main__":
    main()
