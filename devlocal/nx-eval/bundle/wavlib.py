#!/usr/bin/env python3
"""Minimal deterministic WAV I/O + DSP helpers (numpy + stdlib only).

Supports RIFF WAVE PCM 16-bit (format tag 1 or 0) and IEEE float32 (tag 3),
any sample rate/channel count. All internal signals are float32 mono arrays
normalized to [-1, 1], or int16 arrays for 16 kHz mono PCM.
"""
from __future__ import annotations

import math
import struct
import wave
from typing import Any, Dict, Tuple

import numpy as np

SR16 = 16000


def read_wav_any(path: str) -> Tuple[np.ndarray, int, Dict[str, Any]]:
    """Return (float32 mono mix if multi-channel, sr, meta)."""
    with open(path, "rb") as fh:
        raw = fh.read()
    if raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise ValueError(f"not RIFF/WAVE: {path}")
    i = 12
    fmt = None
    data = None
    while i + 8 <= len(raw):
        cid = raw[i : i + 4]
        sz = struct.unpack_from("<I", raw, i + 4)[0]
        body = raw[i + 8 : i + 8 + sz]
        if cid == b"fmt ":
            audio_fmt, ch, sr, _br, _ba, bits = struct.unpack_from("<HHIIHH", body, 0)
            fmt = {"format": audio_fmt, "channels": ch, "sr": sr, "bits": bits}
        elif cid == b"data":
            data = body
            if fmt is not None:
                break
        i += 8 + sz + (sz & 1)
    if fmt is None or data is None:
        raise ValueError(f"missing fmt/data chunk: {path}")
    ch = int(fmt["channels"])
    sr = int(fmt["sr"])
    tag = int(fmt["format"])
    if tag in (0, 1) and fmt["bits"] == 16:
        arr = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
    elif tag in (0, 1) and fmt["bits"] == 8:
        arr = (np.frombuffer(data, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif tag == 3 and fmt["bits"] == 32:
        arr = np.frombuffer(data, dtype="<f4").astype(np.float32)
    else:
        raise ValueError(f"unsupported WAV format {fmt} in {path}")
    arr = arr[: len(arr) - (len(arr) % ch)].reshape(-1, ch)
    if ch > 1:
        arr = arr.mean(axis=1)
    else:
        arr = arr.reshape(-1)
    return np.clip(arr, -1.0, 1.0).astype(np.float32), sr, fmt


def read_wav_raw(path: str) -> Tuple[bytes, int, int, int]:
    """Return raw data chunk bytes + sr/channels/bits for protocol raw tests."""
    with open(path, "rb") as fh:
        raw = fh.read()
    if raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise ValueError(f"not RIFF/WAVE: {path}")
    i = 12
    fmt = None
    data = None
    while i + 8 <= len(raw):
        cid = raw[i : i + 4]
        sz = struct.unpack_from("<I", raw, i + 4)[0]
        body = raw[i + 8 : i + 8 + sz]
        if cid == b"fmt ":
            audio_fmt, ch, sr, _br, _ba, bits = struct.unpack_from("<HHIIHH", body, 0)
            fmt = (audio_fmt, ch, sr, bits)
        elif cid == b"data":
            data = body
            if fmt is not None:
                break
        i += 8 + sz + (sz & 1)
    if fmt is None or data is None:
        raise ValueError(f"missing fmt/data chunk: {path}")
    return data, int(fmt[2]), int(fmt[1]), int(fmt[3])


def read_wav16(path: str) -> Tuple[np.ndarray, int]:
    """Read float32 mono + original sr."""
    arr, sr, _meta = read_wav_any(path)
    return arr, sr


def write_wav_pcm16(
    path: str,
    samples: np.ndarray,
    sr: int = SR16,
    channels: int = 1,
) -> None:
    """Write int16 or float32 array (1-D mono or 2-D NxCh) as PCM16 WAV."""
    arr = np.asarray(samples)
    if arr.dtype == np.float32 or arr.dtype == np.float64:
        arr = np.clip(arr, -1.0, 1.0)
        arr = np.round(arr * 32767.0).astype(np.int16)
    else:
        arr = arr.astype(np.int16)
    if arr.ndim == 1:
        if channels != 1:
            arr = np.repeat(arr[:, None], channels, axis=1)
    else:
        channels = arr.shape[1]
    inter = np.ascontiguousarray(arr).reshape(-1)
    with wave.open(path, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(int(sr))
        w.writeframes(inter.astype("<i2").tobytes())


def write_wav_float32(
    path: str,
    samples: np.ndarray,
    sr: int = SR16,
    channels: int = 1,
) -> None:
    arr = np.asarray(samples, dtype=np.float32)
    if arr.ndim == 1:
        arr = arr[:, None]
    if arr.shape[1] != channels:
        arr = np.repeat(arr[:, :1], channels, axis=1)
    data = np.ascontiguousarray(arr).astype("<f4").tobytes()
    ch = int(arr.shape[1])
    ba = ch * 4
    br = int(sr) * ba
    hdr = b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE"
    fmt = b"fmt " + struct.pack("<IHHIIHH", 16, 3, ch, int(sr), br, ba, 32)
    body = b"data" + struct.pack("<I", len(data))
    with open(path, "wb") as fh:
        fh.write(hdr + fmt + body + data)


def resample_fft(x: np.ndarray, sr_in: int, sr_out: int) -> np.ndarray:
    """Deterministic band-limited resample via FFT (mono float32)."""
    x = np.asarray(x, dtype=np.float32)
    if sr_in == sr_out or len(x) == 0:
        return x.copy()
    n_in = len(x)
    n_out = int(round(n_in * sr_out / float(sr_in)))
    if n_out <= 0:
        return np.zeros(0, dtype=np.float32)
    # Use rfft zero-padding/truncation (appropriate for periodic extension of
    # bounded clips; fade-free block handling is not needed for 1-6 s clips).
    spec = np.fft.rfft(x.astype(np.float64))
    k_out = n_out // 2 + 1
    out_spec = np.zeros(k_out, dtype=np.complex128)
    k_copy = min(len(spec), k_out)
    out_spec[:k_copy] = spec[:k_copy]
    y = np.fft.irfft(out_spec, n=n_out) * (float(n_out) / float(n_in))
    return np.clip(y, -1.0, 1.0).astype(np.float32)


def to_s16_16k(x: np.ndarray, sr: int) -> np.ndarray:
    y = resample_fft(np.asarray(x, dtype=np.float32), sr, SR16) if sr != SR16 else np.asarray(x, dtype=np.float32)
    return np.clip(np.round(y * 32767.0), -32768, 32767).astype(np.int16)


def active_mask_frames(x: np.ndarray, sr: int = SR16, frame_ms: float = 20.0, rel_thr: float = 0.03) -> np.ndarray:
    """Boolean sample mask of active speech frames (rms > rel_thr * max frame rms)."""
    x = np.asarray(x, dtype=np.float32)
    fl = max(1, int(round(sr * frame_ms / 1000.0)))
    nf = len(x) // fl
    if nf == 0:
        return np.zeros(len(x), dtype=bool)
    fr = x[: nf * fl].reshape(nf, fl)
    rms = np.sqrt(np.mean(fr * fr, axis=1))
    thr = max(rel_thr * float(rms.max()), 1e-5)
    act = rms >= thr
    mask = np.zeros(len(x), dtype=bool)
    mask[: nf * fl] = np.repeat(act, fl)
    return mask


def rms_active(x: np.ndarray, sr: int = SR16) -> float:
    m = active_mask_frames(x, sr)
    if not m.any():
        return float(np.sqrt(np.mean(np.asarray(x, dtype=np.float64) ** 2)) if len(x) else 0.0)
    y = np.asarray(x, dtype=np.float64)[m]
    return float(np.sqrt(np.mean(y * y)))


def db(x: float, floor: float = 1e-9) -> float:
    return 20.0 * math.log10(max(abs(float(x)), floor))


def peak(x: np.ndarray) -> float:
    return float(np.max(np.abs(x))) if len(x) else 0.0


def audio_stats(x: np.ndarray, sr: int = SR16) -> Dict[str, Any]:
    x = np.asarray(x, dtype=np.float32)
    n = len(x)
    if n == 0:
        return {"samples": 0, "duration_ms": 0.0, "peak_dbfs": None, "rms_dbfs": None}
    p = peak(x)
    rms_all = float(np.sqrt(np.mean(x.astype(np.float64) ** 2)))
    ra = rms_active(x, sr)
    m = active_mask_frames(x, sr)
    act_s = float(m.sum()) / float(sr)
    return {
        "samples": int(n),
        "duration_ms": round(n / float(sr) * 1000.0, 1),
        "peak": round(p, 5),
        "peak_dbfs": round(db(p), 2),
        "rms_dbfs": round(db(rms_all), 2),
        "active_rms_dbfs": round(db(ra), 2),
        "active_ms": round(act_s * 1000.0, 1),
        "silence_ratio": round(1.0 - float(m.sum()) / float(n), 4),
        "clip_frac": round(float(np.mean(np.abs(x) >= 0.9999)), 6),
    }


def trim_silence_s16(data: np.ndarray, thr: int = 180, pad_ms: int = 20, sr: int = SR16) -> np.ndarray:
    data = np.asarray(data, dtype=np.int16)
    n = len(data)
    win = sr // 100
    nf = n // win
    if nf == 0:
        return data
    amps = np.abs(data[: nf * win].astype(np.int32)).reshape(nf, win).max(axis=1)
    idx = np.where(amps >= thr)[0]
    if len(idx) == 0:
        return data
    a = max(0, int(idx[0] * win - pad_ms * sr / 1000))
    b = min(n, int((idx[-1] + 1) * win + pad_ms * sr / 1000))
    return data[a:b]


def fft_filter(x: np.ndarray, sr: int, hp_hz: float = 0.0, lp_hz: float = 0.0) -> np.ndarray:
    """Zero-phase brick-ish FFT band filter with raised cosine edge (np only)."""
    x = np.asarray(x, dtype=np.float32)
    n = len(x)
    if n == 0:
        return x
    spec = np.fft.rfft(x.astype(np.float64))
    freqs = np.fft.rfftfreq(n, d=1.0 / sr)
    w = np.ones_like(freqs)
    if lp_hz > 0:
        edge = max(lp_hz * 0.1, 50.0)
        lo = max(0.0, lp_hz - edge)
        hi = lp_hz
        w *= np.where(freqs <= lo, 1.0, np.where(freqs >= hi, 0.0, 0.5 * (1 + np.cos(np.pi * (freqs - lo) / (hi - lo)))))
    if hp_hz > 0:
        edge = max(hp_hz * 0.1, 20.0)
        lo = max(0.0, hp_hz - edge)
        hi = hp_hz + edge
        w *= np.where(freqs >= hi, 1.0, np.where(freqs <= lo, 0.0, 0.5 * (1 - np.cos(np.pi * (freqs - lo) / (hi - lo)))))
    y = np.fft.irfft(spec * w, n=n)
    return y.astype(np.float32)
