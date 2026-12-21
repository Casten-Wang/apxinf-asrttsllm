import json, struct
from collections import Counter

DT = {"F64": 8, "F32": 4, "F16": 2, "BF16": 2, "I64": 8, "I32": 4, "I16": 2,
      "I8": 1, "U8": 1, "BOOL": 1}

def read_header(path):
    with open(path, "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        return json.loads(f.read(n))

p = "/home/wwxq/Projects/users/wangchaofan/qwen3-tts/models/Qwen3-TTS-12Hz-1.7B-Base/speech_tokenizer/model.safetensors"
h = read_header(p)
ts = []
for k, v in h.items():
    if k == "__metadata__":
        continue
    n = 1
    for d in v["shape"]:
        n *= d
    ts.append((k, n * DT[v["dtype"]]))

print("total tensors", len(ts), "bytes", sum(t[1] for t in ts))
pref = Counter(k.split(".")[0] for k, _ in ts)
print("\ntop-level prefixes:", pref)
for pre in pref:
    sub = [t for t in ts if t[0].split(".")[0] == pre]
    print("  %-24s %4d tensors  %10d B  (%.2f MiB)" % (pre, len(sub), sum(t[1] for t in sub), sum(t[1] for t in sub) / 1048576.0))

print("\n--- two-level prefixes ---")
p2 = Counter(".".join(k.split(".")[:2]) for k, _ in ts)
for pre, c in p2.most_common(20):
    sub = [t for t in ts if ".".join(t[0].split(".")[:2]) == pre]
    print("  %-34s %4d  %10d B (%.2f MiB)" % (pre, c, sum(t[1] for t in sub), sum(t[1] for t in sub) / 1048576.0))

TARGET = 228056450
print("\nTARGET loaded bytes =", TARGET)
names = sorted(pref)
import itertools
for r in range(1, len(names) + 1):
    for combo in itertools.combinations(names, r):
        s = sum(t[1] for t in ts if t[0].split(".")[0] in combo)
        c = sum(1 for t in ts if t[0].split(".")[0] in combo)
        if abs(s - TARGET) < 200000:
            print("  MATCH prefixes", combo, "bytes", s, "tensors", c)
