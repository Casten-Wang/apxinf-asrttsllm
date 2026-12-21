import json, struct, itertools
from collections import Counter

DT = {"F64": 8, "F32": 4, "F16": 2, "BF16": 2, "I64": 8, "I32": 4, "I16": 2, "I8": 1, "U8": 1, "BOOL": 1}
p = "/home/wwxq/Projects/users/wangchaofan/qwen3-tts/models/Qwen3-TTS-12Hz-1.7B-Base/speech_tokenizer/model.safetensors"
with open(p, "rb") as f:
    n = struct.unpack("<Q", f.read(8))[0]
    h = json.loads(f.read(n))
ts = []
for k, v in h.items():
    if k == "__metadata__": continue
    nn = 1
    for d in v["shape"]: nn *= d
    ts.append((k, nn * DT[v["dtype"]], tuple(v["shape"]), v["dtype"]))

TARGET, TN = 228056450, 253
groups = {}
for k, b, s, d in ts:
    g = ".".join(k.split(".")[:2])
    groups.setdefault(g, []).append((k, b, s, d))

names = list(groups)
print("groups:", names)
sol = []
for r in range(1, len(names) + 1):
    for combo in itertools.combinations(names, r):
        sub = [t for g in combo for t in groups[g]]
        if len(sub) == TN and abs(sum(t[1] for t in sub) - TARGET) < 5000:
            sol.append((combo, sum(t[1] for t in sub), len(sub)))
print("exact (count+bytes) matches:", sol)

# fall back: closest by bytes with any count
best = []
for r in range(1, len(names) + 1):
    for combo in itertools.combinations(names, r):
        sub = [t for g in combo for t in groups[g]]
        d = abs(sum(t[1] for t in sub) - TARGET)
        best.append((d, combo, sum(t[1] for t in sub), len(sub)))
best.sort()
print("\nclosest 5 by bytes:")
for d, combo, b, c in best[:5]:
    print("  d=%9d  %s  bytes=%d  tensors=%d" % (d, combo, b, c))
