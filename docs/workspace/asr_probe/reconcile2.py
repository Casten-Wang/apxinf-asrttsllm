import json
import struct
import collections
import os

P = "/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-0.6B-apxinf"
fp = os.path.join(P, "weights.safetensors")
n = struct.unpack("<Q", open(fp, "rb").read(8))[0]
hdr = json.loads(open(fp, "rb").read(8 + n)[8:])


def round_up(b):
    p4 = (b + 4095) // 4096 * 4096
    if b <= (1 << 20):
        return p4
    if b <= (2 << 20):
        return 2 << 20
    return p4


def read(path):
    out = []
    for line in open(path):
        f = line.split()
        if len(f) >= 2 and f[0].isdigit() and f[1].isdigit():
            out.append(int(f[1]))
    return out


pre = read("/Users/wwxq/Documents/ApxInf_December/asr_probe/nv_pretrained.txt")
warm = read("/Users/wwxq/Documents/ApxInf_December/asr_probe/nv_warm.txt")
weights = collections.Counter(round_up(v["data_offsets"][1] - v["data_offsets"][0])
                              for k, v in hdr.items() if k != "__metadata__")
cp = collections.Counter(pre)
cw = collections.Counter(warm)

print("handles: pretrained=%d (%.2f MiB)  warm=%d (%.2f MiB)"
      % (len(pre), sum(pre) / 1048576.0, len(warm), sum(warm) / 1048576.0))
print("weights: %d tensors, %.2f MiB"
      % (sum(weights.values()),
         sum(b * c for b, c in weights.items()) / 1048576.0))

tot = 0
cnt = 0
print("\n--- residual = warm - pretrained - weights ---")
for b in sorted(set(cp) | set(cw) | set(weights), reverse=True):
    d = cw[b] - cp[b] - weights[b]
    if d:
        tot += b * d
        cnt += d
        print("%12d %9.4f MiB  d=%+4d  %+9.2f MiB"
              % (b, b / 1048576.0, d, b * d / 1048576.0))
print("\nresidual: %+d handles  %+.2f MiB" % (cnt, tot / 1048576.0))
