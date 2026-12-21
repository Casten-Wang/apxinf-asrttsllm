import json, struct, sys, os
from collections import Counter

DRIVER = {
    "le1m": 4096,
    "1to2m": 2 * 1048576,
    "gt2m": 4096,
}

def round_up(n, g):
    return (n + g - 1) // g * g

def driver_alloc(nbytes):
    mib = nbytes / 1048576.0
    if mib <= 1.0:
        return round_up(nbytes, 4096)
    if mib <= 2.0:
        return 2 * 1048576
    return round_up(nbytes, 4096)

DT = {"F64": 8, "F32": 4, "F16": 2, "BF16": 2, "I64": 8, "I32": 4, "I16": 2,
      "I8": 1, "U8": 1, "BOOL": 1, "F8_E4M3": 1, "F8_E5M2": 1}

def read_header(path):
    with open(path, "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        return json.loads(f.read(n))

def tensors(path, prefix=""):
    h = read_header(path)
    out = []
    for k, v in h.items():
        if k == "__metadata__":
            continue
        shape = v["shape"]
        nelem = 1
        for d in shape:
            nelem *= d
        nb = nelem * DT[v["dtype"]]
        out.append((prefix + k, nb, tuple(shape), v["dtype"]))
    return out

files = [
    ("talker", "/home/wwxq/Projects/users/wangchaofan/qwen3-tts/models/Qwen3-TTS-12Hz-1.7B-Base/model.safetensors"),
    ("code2wav", "/home/wwxq/Projects/users/wangchaofan/qwen3-tts/models/Qwen3-TTS-12Hz-1.7B-Base/speech_tokenizer/model.safetensors"),
]

all_t = []
for tag, p in files:
    ts = tensors(p, tag + "/")
    tot = sum(t[1] for t in ts)
    print("%s: %d tensors, %.2f MiB logical" % (tag, len(ts), tot / 1048576.0))
    all_t += ts
print("TOTAL %d tensors, %.2f MiB logical\n" % (len(all_t), sum(t[1] for t in all_t) / 1048576.0))

# --- per-tensor 1:1 allocation model ---
buckets = Counter()
for name, nb, shape, dt in all_t:
    buckets[driver_alloc(nb)] += 1

print("=== MODEL A: every tensor its own nvmap handle, driver rounding ===")
tot_handles = sum(buckets.values())
tot_bytes = sum(b * c for b, c in buckets.items())
print("handles=%d  total=%.2f MiB" % (tot_handles, tot_bytes / 1048576.0))
for b, c in sorted(buckets.items(), key=lambda kv: -kv[0]):
    if b / 1048576.0 >= 0.001:
        print("  %5d x %8.2f MiB = %9.2f MiB" % (c, b / 1048576.0, c * b / 1048576.0))

# --- the (1,2] MiB band in detail ---
band = [t for t in all_t if 1.0 < t[1] / 1048576.0 <= 2.0]
real = sum(t[1] for t in band)
alloc = len(band) * 2 * 1048576
print("\n=== tensors in the (1 MiB, 2 MiB] band -> forced to 2.00 MiB ===")
print("count=%d  real=%.2f MiB  allocated=%.2f MiB  WASTE=%.2f MiB"
      % (len(band), real / 1048576.0, alloc / 1048576.0, (alloc - real) / 1048576.0))
band.sort(key=lambda t: -t[1])
for name, nb, shape, dt in band:
    print("  %8.3f MiB -> 2.000  (waste %6.3f)  %s %s %s"
          % (nb / 1048576.0, (2 * 1048576 - nb) / 1048576.0, name, list(shape), dt))

exact2 = [t for t in all_t if t[1] == 2 * 1048576]
print("\ntensors whose real size is EXACTLY 2 MiB: %d" % len(exact2))
for name, nb, shape, dt in exact2[:10]:
    print("  %s %s %s" % (name, list(shape), dt))
