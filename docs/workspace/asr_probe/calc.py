#!/usr/bin/env python3
"""Recompute every qwen3-asr 0.6B allocation size and match it to the observed
nvmap histogram. Pure arithmetic from the config constants, so the numbers can
be audited against the source lines quoted in the report."""

MiB = 1048576.0

# --- geometry: verify-5a56834 / pr219-sota (1.7B defaults) vs unified (0.6B gate)
G = dict(
    # audio tower (0.6B)
    N_CHUNKS=30, CHUNK_FRAMES=100, MEL_BINS=128, CONV_CH=480, CONV_K=3,
    FRAMES=3000, POST_CNN_TIME=13, FREQ_BINS=16,
    ENC_DMODEL=896, ENC_LAYERS=18, ENC_HEADS=14, ENC_FF=3584,
    OUTPUT_DIM=1024,
    # text decoder (0.6B)
    TXT_HIDDEN=1024, TXT_LAYERS=28, TXT_HEADS=16, TXT_KV_HEADS=8,
    TXT_HEAD_DIM=128, TXT_INTER=3072, VOCAB=151936, KV_CAPACITY=1024,
    BF16=2,
)

# observed: full 30 s window => valid_frames 3000 => n = 30 chunks * 13 = 390
N_FULL = 30 * 13          # 390  packed post-CNN positions at 30 s
N_1S = 1 * 13             # 13   at 1 s


def rows(label, count, size_bytes, formula):
    return dict(label=label, count=count, size=size_bytes,
                mib=size_bytes / MiB, total=count * size_bytes / MiB,
                formula=formula)


def build(n, valid_frames, tag):
    b = G["BF16"]
    out = []

    # ---- audio tower conv stack (encoder.rs:310-318) -----------------------
    c1_h, c1_w = 50, 64
    c2_h, c2_w = 25, 32
    c3_h, c3_w = 13, 16
    out.append(rows(f"conv1 [{G['N_CHUNKS']},{c1_h},{c1_w},{G['CONV_CH']}] bf16",
                    1, G["N_CHUNKS"] * c1_h * c1_w * G["CONV_CH"] * b,
                    "30*50*64*480*2"))
    out.append(rows(f"gelu1 [{G['N_CHUNKS']*c1_h*c1_w},{G['CONV_CH']}] bf16",
                    1, G["N_CHUNKS"] * c1_h * c1_w * G["CONV_CH"] * b,
                    "96000*480*2"))
    out.append(rows("conv2 [30,25,32,480] bf16", 1,
                    G["N_CHUNKS"] * c2_h * c2_w * G["CONV_CH"] * b,
                    "30*25*32*480*2"))
    out.append(rows("gelu2 [12000,480] bf16", 1,
                    G["N_CHUNKS"] * c2_h * c2_w * G["CONV_CH"] * b,
                    "12000*480*2"))
    out.append(rows("conv3 [30,13,16,480] bf16", 1,
                    G["N_CHUNKS"] * c3_h * c3_w * G["CONV_CH"] * b,
                    "30*13*16*480*2"))
    out.append(rows("gelu3 [6240,480] bf16", 1,
                    G["N_CHUNKS"] * c3_h * c3_w * G["CONV_CH"] * b,
                    "6240*480*2"))
    out.append(rows("conv_out [390,1024] bf16 — 0.6B ENC_DMODEL=896? see note", 1,
                    G["N_CHUNKS"] * G["POST_CNN_TIME"] * G["ENC_DMODEL"] * b,
                    "390*896*2"))

    # ---- n-dependent audio tower (encoder.rs:319-336) ---------------------
    D, FF, O = G["ENC_DMODEL"], G["ENC_FF"], G["OUTPUT_DIM"]
    n_blocks = [
        ("hidden[0] [n,ENC_DMODEL]", n * D * b, f"{n}*{D}*2"),
        ("hidden[1] [n,ENC_DMODEL]", n * D * b, f"{n}*{D}*2"),
        ("normed   [n,ENC_DMODEL]", n * D * b, f"{n}*{D}*2"),
        ("q        [n,ENC_DMODEL]", n * D * b, f"{n}*{D}*2"),
        ("k        [n,ENC_DMODEL]", n * D * b, f"{n}*{D}*2"),
        ("v        [n,ENC_DMODEL]", n * D * b, f"{n}*{D}*2"),
        ("attn_out [n,ENC_DMODEL]", n * D * b, f"{n}*{D}*2"),
        ("attn_proj[n,ENC_DMODEL]", n * D * b, f"{n}*{D}*2"),
        ("normed2  [n,ENC_DMODEL]", n * D * b, f"{n}*{D}*2"),
        ("inner      [n,ENC_FF]", n * FF * b, f"{n}*{FF}*2"),
        ("inner_gelu [n,ENC_FF]", n * FF * b, f"{n}*{FF}*2"),
        ("outer    [n,ENC_DMODEL]", n * D * b, f"{n}*{D}*2"),
        ("ln_post  [n,ENC_DMODEL]", n * D * b, f"{n}*{D}*2"),
        ("proj1    [n,ENC_DMODEL]", n * D * b, f"{n}*{D}*2"),
        ("proj1_gelu[n,ENC_DMODEL]", n * D * b, f"{n}*{D}*2"),
        ("projected [n,OUTPUT_DIM]", n * O * b, f"{n}*{O}*2"),
    ]
    for label, size, f in n_blocks:
        out.append(rows(f"[tower] {label}", 1, size, f))

    # ---- prefill workspace (decoder.rs:472-498), T = prompt_len -----------
    T = 9 + n + 9   # prefix 9 + audio pads n + suffix 9
    H, KV, I = G["TXT_HIDDEN"], G["TXT_KV_HEADS"] * G["TXT_HEAD_DIM"], G["TXT_INTER"]
    prefill = [
        ("hidden[0] [T,H]", T * H * b, f"{T}*{H}*2"),
        ("hidden[1] [T,H]", T * H * b, f"{T}*{H}*2"),
        ("normed    [T,H]", T * H * b, f"{T}*{H}*2"),
        ("q         [T,H]", T * H * b, f"{T}*{H}*2"),
        ("k         [T,KV]", T * KV * b, f"{T}*{KV}*2"),
        ("v         [T,KV]", T * KV * b, f"{T}*{KV}*2"),
        ("q_normed  [T*16,128]", T * G["TXT_HEADS"] * 128 * b, f"{T}*16*128*2"),
        ("k_normed  [T*8,128]", T * G["TXT_KV_HEADS"] * 128 * b, f"{T}*8*128*2"),
        ("attn_out  [T,H]", T * H * b, f"{T}*{H}*2"),
        ("attn_proj [T,H]", T * H * b, f"{T}*{H}*2"),
        ("normed2   [T,H]", T * H * b, f"{T}*{H}*2"),
        ("fused     [T,2*INTER]", T * 2 * I * b, f"{T}*{2*I}*2"),
        ("inner     [T,INTER]", T * I * b, f"{T}*{I}*2"),
        ("outer     [T,H]", T * H * b, f"{T}*{H}*2"),
        ("final_norm[T,H]", T * H * b, f"{T}*{H}*2"),
    ]
    prefill_total = 0
    for label, size, f in prefill:
        out.append(rows(f"[prefill] {label}", 1, size, f))
        prefill_total += size
    # logits [1,VOCAB] is the big one
    out.append(rows("[prefill] logits [1,VOCAB]", 1, 1 * G["VOCAB"] * b, f"1*{G['VOCAB']}*2"))

    # ---- KV cache (decoder.rs:239-247) -----------------------------------
    kv_bytes = G["KV_CAPACITY"] * KV * b
    out.append(rows(f"KV cache x{G['TXT_LAYERS']} layers x 2 (k,v)", 2 * G["TXT_LAYERS"], kv_bytes,
                    f"1024*{KV}*2"))

    for r in out:
        if r["size"] >= 10 * MiB:
            print(f"{r['count']:>3} x {r['mib']:>9.4f} MiB  ={r['total']:>8.2f}  "
                  f"{r['label']:<46} {r['formula']}")
    print()
    print(f"prefill T={T} n={n} total_prefill_no_logits={prefill_total/MiB:.2f} MiB")


if __name__ == "__main__":
    print("=== 30 s full window (valid_frames=3000, n=390) ===")
    build(N_FULL, 3000, "30s")
