#!/usr/bin/env python3
"""Build a fixed 16 kHz eval corpus for the ASR A/B (bytes frozen once)."""
import pathlib

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

OUT = pathlib.Path("/tmp/asr_gelu_eval/wav16k")
OUT.mkdir(parents=True, exist_ok=True)

SRC = [
    ("01_zh_weather", "/home/wwxq/Projects/users/wangchaofan/apxinf-voice/bench/input_zh_weather.wav"),
    ("02_eager_F02T1", "/home/wwxq/Projects/users/wangchaofan/gsv-pr-review-20261112/results/accuracy-final-11131139/wav-apxinf/apxinf-eager-F02-T1.wav"),
    ("03_eager_F09T2", "/home/wwxq/Projects/users/wangchaofan/gsv-pr-review-20261112/results/accuracy-final-11131139/wav-apxinf/apxinf-eager-F09-T2.wav"),
    ("04_eager_F07T2", "/home/wwxq/Projects/users/wangchaofan/gsv-pr-review-20261112/results/accuracy-final-11131139/wav-apxinf/apxinf-eager-F07-T2.wav"),
    ("05_eager_Y03T2", "/home/wwxq/Projects/users/wangchaofan/gsv-pr-review-20261112/results/accuracy-final-11131139/wav-apxinf/apxinf-eager-Y03-T2.wav"),
]

for name, src in SRC:
    audio, sr = sf.read(src, dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if sr != 16000:
        g = np.gcd(16000, sr)
        audio = resample_poly(audio, 16000 // g, sr // g).astype(np.float32)
    audio = np.ascontiguousarray(audio, dtype=np.float32)
    dst = OUT / f"{name}.wav"
    sf.write(dst, audio, 16000, subtype="PCM_16")
    print(f"{dst}  {len(audio) / 16000:.2f}s  (src {sr} Hz {src.rsplit('/', 1)[-1]})")
