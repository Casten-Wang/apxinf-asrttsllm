#!/usr/bin/env python3
"""SharedWorkspacePool::acquire -- grow while refs live instead of refusing.

Current behaviour (vendor.h:47-69):
    if (pointer != nullptr && bytes < wanted) {
      if (refs != 0) return false;      // <-- caller then cudaMallocs privately
      retired.push_back(pointer); ...
    }

When any preparation still holds a reference, `acquire` refuses to grow, and
BOTH callers (cublas.cu:133, cublaslt.cu:428) fall through to their own
`cudaMalloc`.  Preparations are long-lived (one per GEMM shape per layer), so
`refs` stays non-zero almost always => every distinct shape gets a private
workspace.  Measured on orin1: LLM holds 421 x 8 MiB = 3.4 GiB, TTS 802 x
8 MiB = 6.4 GiB, ASR 453 x 8 MiB = 3.6 GiB -- 13.4 GiB of the 26.5 GiB total.

Retiring instead of refusing is address-safe: `retired` buffers are only freed
in the destructor, so any captured graph keeps a valid pointer.  Rounding the
new size up to a power of two (min 8 MiB) bounds the growth to a handful of
steps instead of one per shape.
"""
import sys

PATH = ("/home/wwxq/Projects/users/wangchaofan/apxinf-unified/crates/"
        "apxinf-cuda-new/native/adapters/gemm/providers/vendor.h")

OLD = """  bool acquire(size_t wanted, void** out) {
    if (wanted == 0) return false;
    if (pointer != nullptr && bytes < wanted) {
      // A capture in flight may still hold the old address; refuse to grow.
      if (refs != 0) return false;
      retired.push_back(pointer);
      pointer = nullptr;
      bytes = 0;
    }
"""

NEW = """  // Round a requested workspace up to a power of two (min 8 MiB) so the pool
  // has to grow only a few times, not once per distinct GEMM shape.
  static size_t pooled_capacity(size_t wanted) {
    size_t cap = 8u * 1024u * 1024u;
    while (cap < wanted) cap <<= 1;
    return cap;
  }

  bool acquire(size_t wanted, void** out) {
    if (wanted == 0) return false;
    wanted = pooled_capacity(wanted);
    if (pointer != nullptr && bytes < wanted) {
      // A capture in flight may still hold the old address. Retire it instead
      // of freeing (retired buffers live until process exit), so every pointer
      // a captured graph baked in stays valid; then grow once to a larger
      // class. Refusing here made each caller cudaMalloc privately, which cost
      // 13.4 GiB across the three services.
      retired.push_back(pointer);
      pointer = nullptr;
      bytes = 0;
    }
"""

text = open(PATH, encoding="utf-8").read()
if "pooled_capacity" in text:
    print("already patched")
    sys.exit(0)
if OLD not in text:
    print("ANCHOR NOT FOUND", file=sys.stderr)
    sys.exit(1)
open(PATH, "w", encoding="utf-8").write(text.replace(OLD, NEW, 1))
print("patched vendor.h")
