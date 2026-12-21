import json, struct, os, collections

P = "/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-0.6B-apxinf"
fp = os.path.join(P, "weights.safetensors")
n = struct.unpack("<Q", open(fp, "rb").read(8))[0]
hdr = json.loads(open(fp, "rb").read(8 + n)[8:])

sizes = collections.defaultdict(list)
for k, v in hdr.items():
    if k == "__metadata__":
        continue
    off = v["data_offsets"]
    sizes[off[1] - off[0]].append((k, v["shape"]))

for target in (4149248, 4147200, 5992448, 5990400, 3317760, 8388608, 5451776, 7647232):
    got = sizes.get(target, [])
    print("%10d  %9.4f MiB  tensors=%d  %s"
          % (target, target / 1048576.0, len(got), got[:4]))
