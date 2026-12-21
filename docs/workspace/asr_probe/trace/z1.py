import ctypes, os, subprocess, collections, sys

PID = os.getpid()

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
    big = ["%d x %d (%.4f MiB)" % (n, b, b / 1048576.0)
           for b, n in sorted(c.items(), reverse=True) if b >= 1048576]
    print("[%-26s] h=%3d  %.2f MiB   %s" % (tag, len(rows),
          sum(rows) / 1048576.0, " ".join(big)), flush=True)
    return rows

def fn(lib, name, restype=ctypes.c_int, argtypes=None):
    f = getattr(lib, name)
    f.restype = restype
    if argtypes:
        f.argtypes = argtypes
    return f

nv("0_baseline")

rt = ctypes.CDLL("libcudart.so.13", mode=ctypes.RTLD_GLOBAL)
fn(rt, "cudaFree")(None)
nv("1_cudart_context")

try:
    bl = ctypes.CDLL("libcublas.so.13", mode=ctypes.RTLD_GLOBAL)
except OSError:
    bl = ctypes.CDLL("libcublas.so.12", mode=ctypes.RTLD_GLOBAL)
h = ctypes.c_void_p()
fn(bl, "cublasCreate_v2")(ctypes.byref(h))
nv("2_cublasCreate")

h2 = ctypes.c_void_p()
lt = None
for so in ("libcublasLt.so.13", "libcublasLt.so.12"):
    try:
        lt = ctypes.CDLL(so, mode=ctypes.RTLD_GLOBAL)
        break
    except OSError:
        pass
if lt:
    fn(lt, "cublasLtCreate")(ctypes.byref(h2))
    nv("3_cublasLtCreate")

dn = None
for so in ("libcudnn.so.9", "libcudnn.so.8"):
    try:
        dn = ctypes.CDLL(so, mode=ctypes.RTLD_GLOBAL)
        break
    except OSError:
        pass
if dn:
    hd = ctypes.c_void_p()
    fn(dn, "cudnnCreate")(ctypes.byref(hd))
    nv("4_cudnnCreate")

print("DONE", flush=True)
