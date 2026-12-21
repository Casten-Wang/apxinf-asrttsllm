#!/usr/bin/env python3
"""Deterministic edge-input WAV matrix generator for NX edge/protocol/soak test.

Outputs 16 kHz mono s16le WAVs plus 8k/44.1k/48k/stereo format variants.
Run locally (macOS say + afconvert) then stage wavs/ + manifest on NX.
"""
import hashlib
import json
import os
import subprocess
import wave

import numpy as np

OUT = "/tmp/nx_edge_20261218/wavs"
TMP = "/tmp/nx_edge_20261218/synth_tmp"
SR = 16000
os.makedirs(OUT, exist_ok=True)
os.makedirs(TMP, exist_ok=True)


def say_raw(text, name):
    aiff = os.path.join(TMP, name + ".aiff")
    wav = os.path.join(TMP, name + ".wav")
    subprocess.run(["say", "-v", "Tingting", "-o", aiff, text], check=True)
    subprocess.run(
        ["afconvert", "-f", "WAVE", "-d", "LEI16@" + str(SR), "-c", "1", aiff, wav],
        check=True,
    )
    w = wave.open(wav, "rb")
    assert w.getnchannels() == 1 and w.getframerate() == SR and w.getsampwidth() == 2
    data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).copy()
    w.close()
    return trim(data)


def trim(data, thr=180, pad_ms=20):
    n = len(data)
    win = 160
    nf = n // win
    amps = np.abs(data[: nf * win].reshape(nf, win)).max(axis=1) if nf else np.array([0])
    idx = np.where(amps >= thr)[0]
    if len(idx) == 0:
        return data
    a = max(0, int(idx[0] * win - pad_ms * SR / 1000))
    b = min(n, int((idx[-1] + 1) * win + pad_ms * SR / 1000))
    return data[a:b]


def save(name, data, sr=SR, channels=1):
    path = os.path.join(OUT, name + ".wav")
    w = wave.open(path, "wb")
    w.setnchannels(channels)
    w.setsampwidth(2)
    w.setframerate(sr)
    w.writeframes(np.asarray(data, dtype=np.int16).tobytes())
    w.close()
    return path


def synth(name, text):
    return save(name, say_raw(text, name))


def synth_parts(name, parts):
    chunks = []
    for i, p in enumerate(parts):
        if isinstance(p, (int, float)):
            chunks.append(np.zeros(int(round(p * SR / 1000)), dtype=np.int16))
        else:
            chunks.append(say_raw(p, f"{name}_{i}"))
    return save(name, np.concatenate(chunks))


def fmt_variant(src_path, name, sr, ch):
    out = os.path.join(OUT, name + ".wav")
    subprocess.run(
        ["afconvert", "-f", "WAVE", "-d", f"LEI16@{sr}", "-c", str(ch), src_path, out],
        check=True,
    )
    # verify header
    w = wave.open(out, "rb")
    assert w.getframerate() == sr and w.getnchannels() == ch and w.getsampwidth() == 2, (
        name, w.getframerate(), w.getnchannels(), w.getsampwidth()
    )
    w.close()
    return out


manifest = {"version": 1, "sr": SR, "wavs": []}


def add(name, category, path, reference=None, expected="one_turn", notes="", extra=None):
    raw = open(path, "rb").read()
    # duration from wav
    w = wave.open(path, "rb")
    dur = w.getnframes() / float(w.getframerate())
    ch, sr = w.getnchannels(), w.getframerate()
    w.close()
    rec = {
        "name": name,
        "file": os.path.basename(path),
        "category": category,
        "duration_s": round(dur, 3),
        "sr": sr,
        "channels": ch,
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "reference": reference,
        "expected": expected,
        "notes": notes,
    }
    if extra:
        rec.update(extra)
    manifest["wavs"].append(rec)
    print(f"{name:34s} {dur:6.2f}s {sr:5d}Hz ch={ch} exp={expected}")


# 1) silence-only (3 s deterministic zeros)
p = save("e01_silence_3s", np.zeros(3 * SR, dtype=np.int16))
add("e01_silence_3s", "silence_only", p, None, "no_turn", "3.0 s exact digital zero")

# 2) noise-only (3 s deterministic seeded white noise, low level ~ -40 dBFS RMS)
rng = np.random.RandomState(20261218)
noise = np.clip(rng.normal(0.0, 320.0, 3 * SR), -32767, 32767).astype(np.int16)
p = save("e02_noise_3s", noise)
add("e02_noise_3s", "noise_only", p, None, "no_turn", "seeded white noise sigma=320 int16 (~-40 dBFS)")

# 3) very short events (<300 ms)
t = np.arange(int(0.030 * SR)) / SR
click = (np.sin(2 * np.pi * 1000 * t) * np.exp(-t / 0.004) * 12000).astype(np.int16)
click[:16] = 0
click[-16:] = 0
p = save("e03_click_30ms", np.concatenate([np.zeros(160, dtype=np.int16), click, np.zeros(160, dtype=np.int16)]))
add("e03_click_30ms", "very_short", p, None, "no_turn", "30 ms damped 1 kHz click + 10 ms pad")

rng2 = np.random.RandomState(7)
nlen = int(0.180 * SR)
cough = rng2.normal(0.0, 5200.0, nlen)
env = np.sin(np.linspace(0, np.pi, nlen)) ** 0.5
cough = np.clip(cough * env, -32767, 32767).astype(np.int16)
p = save("e04_cough_180ms", np.concatenate([np.zeros(160, dtype=np.int16), cough, np.zeros(160, dtype=np.int16)]))
add("e04_cough_180ms", "very_short", p, None, "no_turn_or_blip", "180 ms shaped noise burst")

wd = say_raw("好", "e05_word_hao")
if len(wd) > int(0.280 * SR):
    wd = wd[: int(0.280 * SR)]
p = save("e05_word_short_lt300ms", wd)
add("e05_word_short_lt300ms", "very_short", p, "好", "turn_or_blip", f"spoken 好 trimmed/kept <300 ms (actual {len(wd)/SR*1000:.0f} ms)")

# 4) ultra-long >=30 s with internal pauses (300 ms pauses, statements avoid question-fast tier)
long_parts = [
    "今天上午我去了图书馆，借了两本关于计算机体系结构的书，", 300,
    "回来的路上顺便去超市买了牛奶和水果，", 300,
    "中午在家做了一顿简单的午饭，然后休息了一会儿，", 300,
    "下午我打开电脑整理了这个星期的工作记录，", 300,
    "发现有几个问题需要明天和同事一起讨论，", 300,
    "如果有时间的话还想出去散步二十分钟，", 300,
    "晚上计划把剩下的资料看完，并且准备一下周五的汇报。",
]
p = synth_parts("e06_ultralong_35s_pauses300", long_parts)
with wave.open(p, "rb") as w:
    assert w.getnframes() / SR >= 30.0, (w.getnframes() / SR)
long_ref = "".join(x for x in long_parts if isinstance(x, str))
add("e06_ultralong_35s_pauses300", "ultra_long", p, long_ref, "one_turn_capped",
    ">=30 s with 300 ms internal pauses; Qwen3-ASR request limit 30 s; G caps buffer at EDGE_MAX_BUFFER_SECONDS")

# 5) rapid short turns (4 separate short WAVs)
rapid = [
    ("e07_rapid_1_open_light", "打开灯。"),
    ("e07_rapid_2_time_q", "现在几点了？"),
    ("e07_rapid_3_play_music", "放一首歌。"),
    ("e07_rapid_4_math_q", "三加五等于几？"),
]
for n, txt in rapid:
    p = synth(n, txt)
    add(n, "rapid_short", p, txt, "one_turn", "short turn for rapid sequential scenario")

# 6) two questions in one utterance
p = synth("e08_two_q_contig", "今天天气怎么样？明天天气怎么样？")
add("e08_two_q_contig", "two_questions", p, "今天天气怎么样？明天天气怎么样？", "one_turn",
    "two questions contiguous natural TTS")
p = synth_parts("e08b_two_q_pause80", ["今天天气怎么样？", 80, "明天天气怎么样？"])
add("e08b_two_q_pause80", "two_questions", p, "今天天气怎么样？明天天气怎么样？", "one_turn",
    "two questions 80 ms pause (< 192 ms question endpoint)")
p = synth_parts("e09_two_q_pause400", ["今天天气怎么样？", 400, "明天天气怎么样？"])
add("e09_two_q_pause400", "two_questions", p, "今天天气怎么样？明天天气怎么样？", "one_turn",
    "two questions 400 ms pause (> 192 ms question endpoint -> expected false cut risk)")

# 7) self-correction / restart
p = synth("e10_self_correct_natural", "请帮我订明天去上海的机票，不是，我是说后天去北京的机票。")
add("e10_self_correct_natural", "self_correction", p,
    "请帮我订明天去上海的机票，不是，我是说后天去北京的机票。", "one_turn",
    "natural TTS self-correction")
p = synth_parts("e10b_self_correct_pause300", [
    "请帮我订明天去上海的机票，", 300, "不是，我是说后天去北京的机票。"])
add("e10b_self_correct_pause300", "self_correction", p,
    "请帮我订明天去上海的机票，不是，我是说后天去北京的机票。", "one_turn",
    "self-correction with 300 ms pause before restart")

# 8) code-switch English / numbers / units
p = synth("e11_code_switch", "请把 GPU 的 clock 调到 2.4 GHz，然后告诉我 1024 MB 等于多少 GB？")
add("e11_code_switch", "code_switch", p,
    "请把 GPU 的 clock 调到 2.4 GHz，然后告诉我 1024 MB 等于多少 GB？", "one_turn",
    "Chinese/English/numbers/units mix")

# 9) homophones
p = synth("e12_homophones", "四是四，十是十，十四是十四，四十是四十。")
add("e12_homophones", "homophones", p, "四是四，十是十，十四是十四，四十是四十。", "one_turn",
    "homophone tongue twister")

# 10) punctuation / no punctuation / trailing open
p = synth("e13_no_punct_statement", "北京是中国的首都")
add("e13_no_punct_statement", "punctuation", p, "北京是中国的首都", "one_turn",
    "no trailing punctuation in TTS input")
p = synth("e13b_punct_statement", "北京是中国的首都。")
add("e13b_punct_statement", "punctuation", p, "北京是中国的首都。", "one_turn",
    "same statement with punctuation")
p = synth_parts("e14_trailing_open", ["我本来想今天去爬山，但是"])
add("e14_trailing_open", "punctuation", p, "我本来想今天去爬山，但是", "one_turn",
    "trailing open conjunction (open endpoint tier 80 frames)")

# 11) extreme gain / clipping (base = 今天天气怎么样？)
base = synth("e15_base_weather_q", "今天天气怎么样？")
add("e15_base_weather_q", "normal_ref", base, "今天天气怎么样？", "one_turn", "base utterance also used for gain/format variants")
bdata = np.frombuffer(wave.open(base, "rb").readframes(10**8), dtype=np.int16).astype(np.float32)
quiet = np.clip(bdata * 0.03, -32767, 32767).astype(np.int16)
p = save("e16_quiet_x0p03", quiet)
add("e16_quiet_x0p03", "extreme_gain", p, "今天天气怎么样？", "no_turn_or_turn",
    "speech scaled x0.03 (~-30 dBFS); VAD may reject -> no turn is acceptable")
clip = np.clip(bdata * 8.0, -32767, 32767).astype(np.int16)
p = save("e17_clip_x8", clip)
add("e17_clip_x8", "clipping", p, "今天天气怎么样？", "one_turn",
    "speech scaled x8 hard-clipped to int16 rails")

# 12) sample-rate / channel format variants (client load_pcm handles)
for nm, sr, ch in [
    ("e18_fmt_8k", 8000, 1),
    ("e19_fmt_44k1", 44100, 1),
    ("e20_fmt_48k", 48000, 1),
    ("e21_fmt_16k_stereo", 16000, 2),
    ("e22_fmt_48k_stereo", 48000, 2),
]:
    p = fmt_variant(base, nm, sr, ch)
    add(nm, "format", p, "今天天气怎么样？", "one_turn",
        f"format variant {sr} Hz {ch}ch; nx probe load_pcm resamples/downmixes to 16k mono")

with open("/tmp/nx_edge_20261218/edge_wavs_manifest.json", "w", encoding="utf-8") as fh:
    json.dump(manifest, fh, ensure_ascii=False, indent=2)
print("wrote", len(manifest["wavs"]), "wavs to", OUT)
