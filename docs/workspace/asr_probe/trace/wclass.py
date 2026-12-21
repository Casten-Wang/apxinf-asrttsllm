import json, struct, os, collections, sys

P = "/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-0.6B-apxinf"
fp = os.path.join(P, "weights.safetensors")
n = struct.unpack("<Q", open(fp, "rb").read(8))[0]
hdr = json.loads(open(fp, "rb").read(8 + n)[8:])

def round_up(b):
    # measured driver rule: <=1 MiB -> 4 KiB exact; >1 MiB and <=2 MiB -> 2 MiB;
    # >2 MiB -> 4 KiB exact
    p4 = (b + 4095) // 4096 * 4096
    if b <= (1 << 20):
        return p4
    if b <= (2 << 20):
        return 2 << 20
    return p4

wsizes = []
for k, v in hdr.items():
    if k == "__metadata__":
        continue
    off = v["data_offsets"]
    wsizes.append((off[1] - off[0], k))

print("tensors:", len(wsizes), " exact bytes:", sum(s for s, _ in wsizes),
      " %.2f MiB" % (sum(s for s, _ in wsizes) / 1048576.0))
r = [round_up(s) for s, _ in wsizes]
print("driver-rounded total:", sum(r), " %.2f MiB" % (sum(r) / 1048576.0))

wh = collections.Counter(r)
print("\n--- weight blocks by driver-rounded size (>=2 MiB) ---")
for b, c in sorted(wh.items(), reverse=True):
    if b >= (2 << 20):
        print("%12d  %9.4f MiB  x%d" % (b, b / 1048576.0, c))
print("sum of >=2MiB weight blocks: %.2f MiB"
      % (sum(b * c for b, c in wh.items() if b >= (2 << 20)) / 1048576.0))
print("<2MiB weight blocks: %d, %.2f MiB"
      % (sum(c for b, c in wh.items() if b < (2 << 20)),
         sum(b * c for b, c in wh.items() if b < (2 << 20)) / 1048576.0))

print("\n--- warm nvmap histogram vs weight sizes ---")
warm = collections.Counter()
for line in open(sys.argv[1] if len(sys.argv) > 1 else "/tmp/asr_diag/nv_warm.txt"):
    f = line.split()
    if len(f) >= 2 and f[0].isdigit() and f[1].isdigit():
        warm[int(f[1])] += 1
tot = 0
for b, c in sorted(warm.items(), reverse=True):
    if b < (2 << 20):
        continue
    w = wh.get(b, 0)
    tot += b * (c - w)
    print("%12d %9.4f MiB  nvmap=%3d  weights=%3d  non-weight=%+3d  %+9.2f MiB"
          % (b, b / 1048576.0, c, w, c - w, b * (c - w) / 1048576.0))
print("\nnon-weight bytes in >=2MiB blocks: %.2f MiB" % (tot / 1048576.0))
