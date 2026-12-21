#!/usr/bin/env python3
"""Rewrite the three ASR conv-stack gelu stages to write in place.

Before: conv1/conv2/conv3 each had a full-size sibling buffer (gelu1/2/3)
holding a byte-for-byte copy of the gelu output (115.57 MiB total on the
Qwen3-ASR-0.6B encoder workspace).

After: gelu1/2/3 are zero-copy rank-2 views over conv1/conv2/conv3 (same GPU
handle), so `gelu_exact_into(&ws.convN, &mut ws.geluN)` reads and writes the
same memory. The pointwise bias_activation kernel is elementwise
(`input[i]` read then `output[i]` written) and
`pointwise/contracts.rs` only rejects *partial* overlap, so an exact alias is
the supported contract; the rank-2 `out` requirement of `gelu_exact_into` is
preserved (a raw `&mut ws.conv1` would be rank-4).
"""
import hashlib
import pathlib
import sys

PATH = pathlib.Path(
    "/home/wwxq/Projects/users/wangchaofan/apxinf-unified/"
    "crates/apxinf-model/src/cuda_qwen3_asr/model/encoder.rs"
)

OLD_ALLOC = """        Ok(Self {
            sig: (valid_frames, n),
            conv1: alloc(ctx, &[N_CHUNKS, c1_h, c1_w, CONV_CH])?,
            gelu1: alloc(ctx, &[rows1, CONV_CH])?,
            conv2: alloc(ctx, &[N_CHUNKS, c2_h, c2_w, CONV_CH])?,
            gelu2: alloc(ctx, &[rows2, CONV_CH])?,
            conv3: alloc(ctx, &[N_CHUNKS, c3_h, c3_w, CONV_CH])?,
            gelu3: alloc(ctx, &[rows3, CONV_CH])?,
"""

NEW_ALLOC = """        // The three gelu stages write **in place** into their input conv
        // buffer: `geluN` is a zero-copy rank-2 view over `convN` (same GPU
        // handle, no extra nvmap), so `gelu_exact_into(&convN, &mut geluN)`
        // reads and writes the same memory. The pointwise bias_activation
        // kernel is elementwise (`input[i]` read, then `output[i]` written)
        // and `pointwise/contracts.rs` only rejects *partial* overlap, so an
        // exact alias is supported. This drops the three redundant full-size
        // copies (115.57 MiB for the 0.6B encoder workspace).
        let conv1 = alloc(ctx, &[N_CHUNKS, c1_h, c1_w, CONV_CH])?;
        let gelu1 = conv1.reshape(Shape::new(vec![rows1, CONV_CH]))?;
        let conv2 = alloc(ctx, &[N_CHUNKS, c2_h, c2_w, CONV_CH])?;
        let gelu2 = conv2.reshape(Shape::new(vec![rows2, CONV_CH]))?;
        let conv3 = alloc(ctx, &[N_CHUNKS, c3_h, c3_w, CONV_CH])?;
        let gelu3 = conv3.reshape(Shape::new(vec![rows3, CONV_CH]))?;
        Ok(Self {
            sig: (valid_frames, n),
            conv1,
            gelu1,
            conv2,
            gelu2,
            conv3,
            gelu3,
"""

OLD_DOCS = """    /// conv1 output `[30, 50, 64, 480]`.
    conv1: Tensor,
    /// gelu after conv1 (flattened `[96000, 480]`; take the 4-D view at the
    /// use site).
    gelu1: Tensor,
    /// conv2 output `[30, 25, 32, 480]`.
    conv2: Tensor,
    /// gelu after conv2 (flattened `[12000, 480]`).
    gelu2: Tensor,
    /// conv3 output `[30, 13, 16, 480]`.
    conv3: Tensor,
    /// gelu after conv3 (flattened `[6240, 480]`, i.e. the row-major
    /// `[390, 7680]`).
    gelu3: Tensor,
"""

NEW_DOCS = """    /// conv1 output `[30, 50, 64, 480]`; gelu1 writes this **in place**.
    conv1: Tensor,
    /// Zero-copy rank-2 view over `conv1` (`[96000, 480]`, same GPU handle):
    /// the gelu destination alias, so no separate buffer is allocated. Take
    /// the 4-D view at the use site.
    gelu1: Tensor,
    /// conv2 output `[30, 25, 32, 480]`; gelu2 writes this **in place**.
    conv2: Tensor,
    /// Zero-copy rank-2 view over `conv2` (`[24000, 480]`, same GPU handle).
    gelu2: Tensor,
    /// conv3 output `[30, 13, 16, 480]`; gelu3 writes this **in place**.
    conv3: Tensor,
    /// Zero-copy rank-2 view over `conv3` (`[6240, 480]`, i.e. the row-major
    /// `[390, 7680]`; same GPU handle).
    gelu3: Tensor,
"""

OLD_COMMENT = """    // Each conv writes its persistent conv buffer and each gelu its persistent
    // flattened buffer (numerical path unchanged).
"""

NEW_COMMENT = """    // Each conv writes its persistent conv buffer and each gelu transforms
    // that same buffer in place through its flattened rank-2 alias view
    // (numerical path unchanged).
"""


def main() -> int:
    src = PATH.read_text()
    before_md5 = hashlib.md5(src.encode()).hexdigest()
    print(f"before md5: {before_md5}")
    for name, old, new in (
        ("alloc block", OLD_ALLOC, NEW_ALLOC),
        ("struct docs", OLD_DOCS, NEW_DOCS),
        ("conv-stack comment", OLD_COMMENT, NEW_COMMENT),
    ):
        n = src.count(old)
        if n != 1:
            print(f"FAIL: {name} matched {n} times (expected 1)", file=sys.stderr)
            return 1
        src = src.replace(old, new)
        print(f"ok: patched {name}")
    PATH.write_text(src)
    print(f"after  md5: {hashlib.md5(src.encode()).hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
