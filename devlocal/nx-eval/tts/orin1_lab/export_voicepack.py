#!/usr/bin/env python3
"""Export Qwen3-TTS-12Hz-1.7B-Base fixed_zh voicepack from any clean WAV+text.

Produces exact `.bf16` / `.i32` / `manifest.json` layout consumed by
`cuda_qwen3_tts/frontend.rs` (pure data files, 100% platform/GLIBC-independent).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

PYDEPS = "/home/wwxq/Projects/users/wangchaofan/qwen3-tts-p1b/pydeps"
if PYDEPS not in sys.path:
    sys.path.insert(0, PYDEPS)

import numpy as np
import torch
from qwen_tts import Qwen3TTSModel

MODEL_DIR = "/home/wwxq/Projects/users/wangchaofan/qwen3-tts/models/Qwen3-TTS-12Hz-1.7B-Base"


def save_bf16(path: Path, t: torch.Tensor) -> None:
    arr = t.detach().float().cpu().reshape(-1, 2048).to(torch.bfloat16)
    u16 = arr.view(torch.uint16).numpy().astype("<u2", copy=False)
    path.write_bytes(u16.tobytes())


@torch.inference_mode()
def export_one(
    wrapper,
    model,
    ref_wav: str,
    ref_text: str | None,
    out_dir: Path,
    language: str = "chinese",
    x_vector_only: bool = False,
    verify_against: Path | None = None,
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    tc = model.config.talker_config
    cfg = model.config
    talker = model.talker

    prompt_items = wrapper.create_voice_clone_prompt(
        ref_audio=ref_wav,
        ref_text=None if x_vector_only else ref_text,
        x_vector_only_mode=x_vector_only,
    )
    item = prompt_items[0]
    speaker_embed = item.ref_spk_embedding.to(talker.device).to(talker.dtype)
    if x_vector_only:
        ref_code = None
        print(f"  [{out_dir.name}] x_vector_only=True spk_norm={float(speaker_embed.float().norm()):.3f}", flush=True)
        ref_ids_body = np.zeros(0, dtype="<i4")
    else:
        ref_code = item.ref_code.to(talker.device)
        print(f"  [{out_dir.name}] ref_code shape={tuple(ref_code.shape)} spk_norm={float(speaker_embed.float().norm()):.3f}", flush=True)
        # Exact ref_ids tokenization matching wrapper.generate_voice_clone
        ref_str = f"<|im_start|>assistant\n{ref_text}<|im_end|>\n"
        ref_tok = wrapper.processor(text=ref_str, return_tensors="pt", padding=True)["input_ids"].to(talker.device)
        ref_ids_body = ref_tok[0, 3:-2].detach().cpu().numpy().astype("<i4")

    # Role tokens: <|im_start|>assistant\n
    role_str = "<|im_start|>assistant\n"
    role_tok = wrapper.processor(text=role_str, return_tensors="pt", padding=True)["input_ids"].to(talker.device)
    role_ids = role_tok[:, :3]

    tts_embeds = talker.text_projection(
        talker.get_text_embeddings()(
            torch.tensor([[cfg.tts_bos_token_id, cfg.tts_eos_token_id, cfg.tts_pad_token_id]],
                         device=talker.device, dtype=torch.long))
    )
    tts_bos_embed, tts_eos_embed, tts_pad_embed = tts_embeds.chunk(3, dim=1)

    language_id = tc.codec_language_id[language.lower()]
    codec_prefill_list = [[tc.codec_think_id, tc.codec_think_bos_id, language_id, tc.codec_think_eos_id]]
    c0 = talker.get_input_embeddings()(torch.tensor(codec_prefill_list, device=talker.device, dtype=torch.long))
    c1 = talker.get_input_embeddings()(torch.tensor([[tc.codec_pad_id, tc.codec_bos_id]], device=talker.device, dtype=torch.long))
    codec_input_embedding = torch.cat([c0, speaker_embed.view(1, 1, -1), c1], dim=1)

    role_embed = talker.text_projection(talker.get_text_embeddings()(role_ids))
    base_embed = torch.cat(
        (tts_pad_embed.expand(-1, codec_input_embedding.shape[1] - 2, -1), tts_bos_embed),
        dim=1
    ) + codec_input_embedding[:, :-1]
    prefix = torch.cat((role_embed, base_embed), dim=1)  # [1, 9, 2048]

    if x_vector_only:
        ref_codec = torch.zeros((0, 2048), dtype=torch.bfloat16, device=talker.device)
    else:
        # Sum 16 codec codebook embeddings for every reference frame
        codec_embed = []
        for i in range(tc.num_code_groups):
            if i == 0:
                codec_embed.append(talker.get_input_embeddings()(ref_code[:, :1]))
            else:
                codec_embed.append(talker.code_predictor.get_input_embeddings()[i - 1](ref_code[:, i:i + 1]))
        ref_codec = torch.cat(codec_embed, dim=1).sum(1)  # [T, 2048]

    save_bf16(out_dir / "prefix.bf16", prefix)
    save_bf16(out_dir / "codec_pad_bos.bf16", c1)
    save_bf16(out_dir / "codec_prefill.bf16", c0)
    save_bf16(out_dir / "role.bf16", role_embed)
    save_bf16(out_dir / "speaker.bf16", speaker_embed)
    save_bf16(out_dir / "tts_bos.bf16", tts_bos_embed)
    save_bf16(out_dir / "tts_eos.bf16", tts_eos_embed)
    save_bf16(out_dir / "tts_pad.bf16", tts_pad_embed)
    if x_vector_only:
        (out_dir / "ref_codec.bf16").write_bytes(b"")
    else:
        save_bf16(out_dir / "ref_codec.bf16", ref_codec)
    (out_dir / "ref_ids.i32").write_bytes(ref_ids_body.tobytes())

    manifest = {
        "source": Path(ref_wav).name,
        "ref_text": "" if x_vector_only else ref_text,
        "ref_codec_frames": int(ref_codec.shape[0]),
        "ref_ids": ref_ids_body.tolist(),
        "codec_prefill_ids": codec_prefill_list[0],
        "language": language,
        "x_vector_only_mode": bool(x_vector_only),
        "note": f"exported from {Path(ref_wav).name} using Qwen3-TTS-12Hz-1.7B-Base bf16 (x_vector_only={x_vector_only})",
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n")
    print(f"  [{out_dir.name}] saved {ref_codec.shape[0]} ref frames, {len(ref_ids_body)} ref_ids -> {out_dir}", flush=True)

    if verify_against is not None and verify_against.is_dir():
        def load_bf16(p: Path) -> np.ndarray:
            u = np.frombuffer(p.read_bytes(), dtype="<u2").astype(np.uint32) << 16
            return u.view(np.float32)
        for fn in ("prefix.bf16", "codec_pad_bos.bf16", "tts_pad.bf16", "tts_eos.bf16", "ref_codec.bf16"):
            a = load_bf16(out_dir / fn)
            b = load_bf16(verify_against / fn)
            if a.shape != b.shape:
                print(f"    VERIFY {fn}: shape mismatch {a.shape} vs {b.shape}")
            else:
                diff = float(np.max(np.abs(a - b)))
                cos = float(np.dot(a, b) / max(np.linalg.norm(a) * np.linalg.norm(b), 1e-12))
                print(f"    VERIFY {fn:20s}: max_abs={diff:.6f} cos={cos:.6f}")
        ra = np.frombuffer((out_dir / "ref_ids.i32").read_bytes(), dtype="<i4")
        rb = np.frombuffer((verify_against / "ref_ids.i32").read_bytes(), dtype="<i4")
        print(f"    VERIFY ref_ids.i32        : exact_eq={np.array_equal(ra, rb)} len={len(ra)}/{len(rb)}")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--device", default="cuda:0")
    p.add_argument("--verify-y03", action="store_true")
    p.add_argument("--mode", choices=["legacy", "official_clone1", "official_clone1_clean", "official_clone1_v2", "official_clone1_v3", "f02_clean"], default="legacy")
    p.add_argument("--out-root", default="/tmp/r4_tts_lab/vps")
    args = p.parse_args()

    print(f"Loading {MODEL_DIR} bf16 on {args.device} ...", flush=True)
    wrapper = Qwen3TTSModel.from_pretrained(MODEL_DIR, device_map=args.device, dtype=torch.bfloat16)
    model = wrapper.model
    out_root = Path(args.out_root)

    if args.mode == "f02_clean":
        from scipy.signal import butter, resample_poly, sosfiltfilt
        src_wav = Path("/home/wwxq/Projects/users/wangchaofan/refs/F02-自然流男.wav")
        dst_dir = Path("/tmp/f02_clean_vps")
        dst_dir.mkdir(parents=True, exist_ok=True)
        dst_wav = dst_dir / "F02_clean_pad80_24k.wav"
        try:
            import soundfile as sf
            x, sr = sf.read(str(src_wav), dtype="float32")
            if x.ndim > 1:
                x = x.mean(axis=1)
            use_sf = True
        except ImportError:
            import wave
            with wave.open(str(src_wav), "rb") as wf:
                sr = wf.getframerate()
                n_ch = wf.getnchannels()
                sampwidth = wf.getsampwidth()
                raw = wf.readframes(wf.getnframes())
            if sampwidth == 2:
                x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
            elif sampwidth == 4:
                x = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
            elif sampwidth == 1:
                x = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
            else:
                raise ValueError(f"Unsupported WAV sample width: {sampwidth}")
            if n_ch > 1:
                x = x.reshape(-1, n_ch).mean(axis=1)
            use_sf = False
        assert sr == 16000, f"expected 16000 Hz, got {sr}"
        print(f"  read {src_wav}: sr={sr} samples={len(x)} dur={len(x)/sr:.3f}s use_sf={use_sf}", flush=True)
        x24 = resample_poly(x, 3, 2).astype(np.float32, copy=False)
        sos = butter(4, 80.0, btype="highpass", fs=24000, output="sos")
        x24 = sosfiltfilt(sos, x24).astype(np.float32, copy=False)
        fade = 240  # 10ms half-Hann
        hann = 0.5 * (1.0 - np.cos(np.pi * np.arange(fade, dtype=np.float32) / fade))
        x24 = x24.copy()
        x24[:fade] *= hann
        x24[-fade:] *= hann[::-1]
        pk = float(np.max(np.abs(x24)))
        assert pk > 0, "F02 audio is silent after conditioning"
        x24 = x24 * (0.68 / pk)
        x_out = np.concatenate([x24, np.zeros(1920, dtype=np.float32)])
        if use_sf:
            sf.write(str(dst_wav), np.clip(x_out, -1.0, 1.0), 24000, subtype="PCM_16")
        else:
            import wave
            pcm16 = np.round(np.clip(x_out, -1.0, 1.0) * 32767.0).astype("<i2")
            with wave.open(str(dst_wav), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(24000)
                wf.writeframes(pcm16.tobytes())
        print(f"  wrote {dst_wav}: sr=24000 samples={len(x_out)} dur={len(x_out)/24000:.3f}s peak={float(np.max(np.abs(x_out))):.4f} rms={float(np.sqrt(np.mean(x_out**2))):.4f}", flush=True)
        specs = [
            ("vp_f02_clean_pad80", str(dst_wav),
             "其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天就能上手了。", False, None),
            ("vp_f02_clean_comma80", str(dst_wav),
             "其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天就能上手了，", False, None),
        ]
    elif args.mode == "official_clone1_v3":
        import soundfile as sf
        x_clean, sr = sf.read("/tmp/qwen_official_refs/clone_1_clean_24k.wav", dtype="float32")
        assert sr == 24000 and len(x_clean) == 76800
        # 560ms (7 frames) and 640ms (8 frames) pure digital silence tail
        x_560 = np.concatenate([x_clean, np.zeros(13440, dtype=np.float32)])
        p560 = "/tmp/qwen_official_refs/clone_1_pad560_24k.wav"
        sf.write(p560, np.clip(x_560, -1.0, 1.0), 24000, subtype="PCM_16")
        x_640 = np.concatenate([x_clean, np.zeros(15360, dtype=np.float32)])
        p640 = "/tmp/qwen_official_refs/clone_1_pad640_24k.wav"
        sf.write(p640, np.clip(x_640, -1.0, 1.0), 24000, subtype="PCM_16")
        p240 = "/tmp/qwen_official_refs/clone_1_pad240_24k.wav"
        print(f"  wrote pad560 ({len(x_560)/24000:.3f}s) & pad640 ({len(x_640)/24000:.3f}s)", flush=True)
        specs = [
            ("vp_qwen_clone1_pad560", p560, "甚至出现交易几乎停滞的情况。", False, None),
            ("vp_qwen_clone1_pad640", p640, "甚至出现交易几乎停滞的情况。", False, None),
            ("vp_qwen_clone1_comma240", p240, "甚至出现交易几乎停滞的情况，", False, None),
        ]
    elif args.mode == "official_clone1_v2":
        import soundfile as sf
        # 1) clone_1_pad240_24k.wav: clean 40-frame speech + 240ms (3 frames) pure zeros
        x_clean, sr = sf.read("/tmp/qwen_official_refs/clone_1_clean_24k.wav", dtype="float32")
        assert sr == 24000 and len(x_clean) == 76800
        x_pad = np.concatenate([x_clean, np.zeros(5760, dtype=np.float32)])
        pad_path = "/tmp/qwen_official_refs/clone_1_pad240_24k.wav"
        sf.write(pad_path, np.clip(x_pad, -1.0, 1.0), 24000, subtype="PCM_16")
        print(f"  wrote {pad_path} len={len(x_pad)} ({len(x_pad)/24000:.3f}s)", flush=True)

        # 2) clone_1_conv_24k.wav: 2-clause conversational prompt in exact official clone_1 voice (zero test overlap)
        conv_text = "你好，我是你的智能语音助手，很高兴今天能为你提供帮助。"
        wavs, osr = wrapper.generate_voice_clone(
            text=conv_text,
            language="Chinese",
            ref_audio="/tmp/qwen_official_refs/clone_1_clean_24k.wav",
            ref_text="甚至出现交易几乎停滞的情况。",
            do_sample=True,
            temperature=0.8,
            top_k=40,
            subtalker_dosample=False,
            repetition_penalty=1.05,
        )
        w0 = np.asarray(wavs[0], dtype=np.float32).squeeze()
        assert osr == 24000, f"expected 24000 got {osr}"
        hop = 240  # 10ms
        n_hop = len(w0) // hop
        rms = np.array([float(np.sqrt(np.mean(w0[i*hop:(i+1)*hop]**2))) for i in range(n_hop)])
        act = np.where(rms > 0.015)[0]
        assert len(act) > 20, f"generated conv ref too quiet/short: max_rms={rms.max():.4f}"
        s_idx = max(0, (int(act[0]) - 1) * hop)   # 10ms before onset
        e_idx = min(len(w0), (int(act[-1]) + 2) * hop)  # 20ms after offset
        seg = w0[s_idx:e_idx].copy()
        pk = float(np.max(np.abs(seg)))
        if pk > 0:
            seg = seg * (0.60 / pk)
        fade = 240  # 10ms half-Hann
        hann = 0.5 * (1.0 - np.cos(np.pi * np.arange(fade, dtype=np.float32) / fade))
        seg[:fade] *= hann
        seg[-fade:] *= hann[::-1]
        # Append 160ms (2 frames) pure digital silence after fade-out
        seg = np.concatenate([seg, np.zeros(3840, dtype=np.float32)])
        conv_path = "/tmp/qwen_official_refs/clone_1_conv_24k.wav"
        sf.write(conv_path, np.clip(seg, -1.0, 1.0), 24000, subtype="PCM_16")
        print(f"  wrote {conv_path} dur={len(seg)/24000:.3f}s trimmed_lead={s_idx/24.0:.1f}ms rms={float(np.sqrt(np.mean(seg**2))):.4f}", flush=True)

        specs = [
            ("vp_qwen_clone1_pad240", pad_path, "甚至出现交易几乎停滞的情况。", False, None),
            ("vp_qwen_clone1_conv24k", conv_path, conv_text, False, None),
        ]
    elif args.mode == "official_clone1_clean":
        ref_txt = "甚至出现交易几乎停滞的情况。"
        specs = [
            ("vp_qwen_clone1_clean", "/tmp/qwen_official_refs/clone_1_clean_24k.wav", ref_txt, False, None),
            ("vp_qwen_clone1_clean_xvec", "/tmp/qwen_official_refs/clone_1_clean_24k.wav", None, True, None),
        ]
    elif args.mode == "official_clone1":
        ref_txt = "甚至出现交易几乎停滞的情况。"
        specs = [
            ("vp_qwen_clone1_icl", "/tmp/qwen_official_refs/clone_1.wav", ref_txt, False, None),
            ("vp_qwen_clone1_24k_icl", "/tmp/qwen_official_refs/clone_1_24k_norm.wav", ref_txt, False, None),
            ("vp_qwen_clone1_xvec", "/tmp/qwen_official_refs/clone_1.wav", None, True, None),
            ("vp_qwen_clone1_24k_xvec", "/tmp/qwen_official_refs/clone_1_24k_norm.wav", None, True, None),
        ]
    else:
        specs = [
            ("vp_f07_doc", "/home/wwxq/Projects/users/wangchaofan/refs/F07-纪录片男声.wav",
             "在这片广袤的青藏高原上，平均海拔超过四千米，空气稀薄而纯净。", False, None),
            ("vp_f02_nat", "/home/wwxq/Projects/users/wangchaofan/refs/F02-自然流男.wav",
             "其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天就能上手了。", False, None),
            ("vp_s01701_f", "/home/wwxq/Projects/users/wangchaofan/refs/S01701-沉稳女声.wav",
             "一件上衣同任何一块麻布一样，不表现价值。这只是证明，上衣在同麻布的价值关系中。", False, None),
        ]
        if args.verify_y03:
            specs.append((
                "vp_y03_check",
                "/home/wwxq/mytest/tts_1220_205249/refs/Y03-王橹杰.wav",
                "我知道人家也没做错什么，但是我就是很烦很烦，然后就完全没法专心看书了。",
                False,
                Path("/home/wwxq/models/Qwen3-TTS-12Hz-1.7B-int8/voicepack/fixed_zh"),
            ))

    for name, wav, text, xvec, verify in specs:
        export_one(wrapper, model, wav, text, out_root / name, x_vector_only=xvec, verify_against=verify)


if __name__ == "__main__":
    main()
