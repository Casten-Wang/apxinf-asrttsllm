import sys, os, ctypes, subprocess, collections

for p in ("/home/wwxq/.nx16g/asr06cb",
          "/home/wwxq/Projects/users/wangchaofan/apxinf-asr-thor/pr219-sota/python/apxinf"):
    if p not in sys.path:
        sys.path.insert(0, p)

mark = ctypes.CDLL("/tmp/asr_diag/cm8.so").apx_mark
mark.argtypes = [ctypes.c_char_p]

import numpy as np

PID = os.getpid()
TAGSFX = os.environ.get("G9_TAG", "graph")

def nv(tag):
    t = subprocess.run(["sudo", "cat",
                        "/sys/kernel/debug/nvmap/handles_by_pid/%d" % PID],
                       capture_output=True, text=True).stdout
    rows = []
    for l in t.splitlines():
        f = l.split()
        if len(f) >= 2 and f[0].isdigit() and f[1].isdigit():
            rows.append(int(f[1]))
    c = collections.Counter(rows)
    print("[nvmap %-24s] h=%3d  %.2f MiB" % (tag, len(rows), sum(rows) / 1048576.0),
          flush=True)
    for b, n in sorted(c.items(), reverse=True):
        if b >= 1048576:
            print("     NVMAP %4d x %10d = %.4f MiB" % (n, b, b / 1048576.0), flush=True)
    return rows

def stage(tag, hist=False):
    mark(("%s/%s" % (TAGSFX, tag)).encode())
    nv(tag)

stage("0_import")
from apxinf.policies.impls.qwen3_asr import Qwen3AsrPolicy
stage("1_import_policy")
pol = Qwen3AsrPolicy.from_pretrained(
    "/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-0.6B-apxinf",
    language="Chinese",
    tokenizer_dir="/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-1.7B-hf")
stage("2_pretrained")
a = np.zeros(16000, dtype=np.float32)
pol.transcribe(a); stage("3_warm1s")
pol.transcribe(a); stage("4_second1s")
b = np.zeros(480000, dtype=np.float32)
pol.transcribe(b); stage("5_30s_first")
pol.transcribe(b); stage("6_30s_again")
pol.transcribe(a); stage("7_back1s")
print("DONE", flush=True)
