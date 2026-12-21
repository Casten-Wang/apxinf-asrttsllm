import json, struct
from collections import Counter

DT = {"F64": 8, "F32": 4, "F16": 2, "BF16": 2, "I64": 8, "I32": 4, "I16": 2, "I8": 1, "U8": 1, "BOOL": 1}
BASE = "/home/wwxq/Projects/users/wangchaofan/qwen3-tts/models/Qwen3-TTS-12Hz-1.7B-Base"

def hdr(p):
    with open(p, "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        return json.loads(f.read(n))

def load(p, keep=None, half=False):
    h = hdr(p); out = []
    for k, v in h.items():
        if k == "__metadata__": continue
        if keep and not keep(k): continue
        nn = 1
        for d in v["shape"]: nn *= d
        b = nn * DT[v["dtype"]]
        if half: b //= 2
        out.append((k, b, tuple(v["shape"]), v["dtype"]))
    return out

def drv(b):
    m = b / 1048576.0
    if m <= 1.0: return -(-b // 4096) * 4096
    if m <= 2.0: return 2 * 1048576
    return -(-b // 4096) * 4096

talker = load(BASE + "/model.safetensors")
c2w = load(BASE + "/speech_tokenizer/model.safetensors", keep=lambda k: k.startswith("decoder."), half=True)

for tag, ts in (("talker(all 480)", talker), ("code2wav decoder->bf16", c2w)):
    tot = sum(t[1] for t in ts)
    print("%-24s %4d tensors  %12d B  %.2f MiB" % (tag, len(ts), tot, tot / 1048576.0))

print("\n### talker: distribution of logical sizes")
le1 = [t for t in talker if t[1] / 1048576.0 <= 1.0]
b12 = [t for t in talker if 1.0 < t[1] / 1048576.0 <= 2.0]
eq2 = [t for t in talker if t[1] == 2 * 1048576]
gt2 = [t for t in talker if t[1] / 1048576.0 > 2.0]
print("  <=1 MiB       : %4d tensors, real %8.2f MiB" % (len(le1), sum(t[1] for t in le1) / 1048576.0))
print("  (1,2] MiB     : %4d tensors, real %8.2f MiB  alloc %8.2f MiB  waste %6.3f MiB"
      % (len(b12), sum(t[1] for t in b12) / 1048576.0, len(b12) * 2.0,
         len(b12) * 2.0 - sum(t[1] for t in b12) / 1048576.0))
print("     of which ==2.000 exactly: %d" % len(eq2))
print("     of which  <2.000        : %d, real %.2f MiB" % (len(b12) - len(eq2), sum(t[1] for t in b12 if t[1] != 2 * 1048576) / 1048576.0))
print("  >2 MiB        : %4d tensors, real %8.2f MiB" % (len(gt2), sum(t[1] for t in gt2) / 1048576.0))

print("\n### talker: the strictly-sub-2MiB members of the (1,2] band, biggest first")
sub = sorted((t for t in b12 if t[1] != 2 * 1048576), key=lambda t: -t[1])
for k, b, s, d in sub[:25]:
    print("  %7.3f MiB  waste %6.3f  %s %s %s" % (b / 1048576.0, 2 - b / 1048576.0, k, list(s), d))
print("  ... total %d such tensors" % len(sub))

print("\n### MODEL A (one handle per tensor, driver rounding) on the real loaded set")
allt = talker + c2w
bk = Counter(drv(t[1]) for t in allt)
print("  handles=%d  total=%.2f MiB" % (sum(bk.values()), sum(b * c for b, c in bk.items()) / 1048576.0))
for b, c in sorted(bk.items(), key=lambda kv: -kv[0])[:16]:
    print("   %5d x %8.2f MiB = %9.2f MiB" % (c, b / 1048576.0, c * b / 1048576.0))

print("\n### if the allocator pools all tensors <=2 MiB into 2 MiB slabs")
small = [t for t in allt if t[1] / 1048576.0 <= 2.0]
sb = sum(t[1] for t in small)
print("  tensors <=2 MiB: %d, logical %.2f MiB" % (len(small), sb / 1048576.0))
print("  perfect 2 MiB packing would need ceil(%.2f/2)=%d slabs = %.2f MiB"
      % (sb / 1048576.0, -(-int(sb) // 2097152), (-(-int(sb) // 2097152)) * 2.0))
