from __future__ import annotations

import math
import os
import threading
from typing import Tuple

import numpy as np
import onnxruntime as ort
from ten_vad import TenVad

_SMART_TURN_CACHE = {}
_SMART_TURN_LOCK = threading.Lock()


def _shared_smart_turn(onnx_path: str):
    """Load the smart-turn ONNX session once per process.

    The websocket handler creates a TurnDetector per connection; loading a
    fresh ORT session (and its two intra-op threads) on every reconnect leaked
    memory/threads and added startup latency. Only the VAD state is per stream.
    """
    key = os.path.abspath(onnx_path)
    with _SMART_TURN_LOCK:
        cached = _SMART_TURN_CACHE.get(key)
        if cached is not None:
            return cached
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        opts.inter_op_num_threads = 1
        sess = ort.InferenceSession(
            onnx_path,
            sess_options=opts,
            providers=["CPUExecutionProvider"],
        )
        cached = (
            sess,
            sess.get_inputs()[0].name,
            _mel_filterbank(),
            np.hanning(400 + 1)[:-1].astype(np.float32),
        )
        _SMART_TURN_CACHE[key] = cached
        return cached


def _mel_filterbank(
    sr: int = 16000,
    n_fft: int = 400,
    n_mels: int = 80,
    fmin: float = 0.0,
    fmax: float = 8000.0,
) -> np.ndarray:
    """Whisper-compatible Slaney mel filterbank (80 x 201)."""
    def hz_to_mel(hz: float) -> float:
        f_sp = 200.0 / 3.0
        min_log_hz = 1000.0
        min_log_mel = min_log_hz / f_sp
        logstep = math.log(6.4) / 27.0
        if hz >= min_log_hz:
            return min_log_mel + math.log(hz / min_log_hz) / logstep
        return hz / f_sp

    def mel_to_hz(mel: np.ndarray) -> np.ndarray:
        f_sp = 200.0 / 3.0
        min_log_hz = 1000.0
        min_log_mel = min_log_hz / f_sp
        logstep = math.log(6.4) / 27.0
        hz = f_sp * mel
        mask = mel >= min_log_mel
        hz[mask] = min_log_hz * np.exp(logstep * (mel[mask] - min_log_mel))
        return hz

    n_freqs = n_fft // 2 + 1
    all_freqs = np.linspace(0, sr / 2.0, n_freqs)
    m_min = hz_to_mel(fmin)
    m_max = hz_to_mel(fmax)
    m_pts = np.linspace(m_min, m_max, n_mels + 2)
    f_pts = mel_to_hz(m_pts)
    f_diff = np.diff(f_pts)

    slopes = f_pts[np.newaxis, :] - all_freqs[:, np.newaxis]
    down_slopes = (-slopes[:, :-2]) / f_diff[:-1]
    up_slopes = slopes[:, 2:] / f_diff[1:]
    fb = np.maximum(0.0, np.minimum(down_slopes, up_slopes))
    enorm = 2.0 / (f_pts[2 : n_mels + 2] - f_pts[:n_mels])
    fb *= enorm[np.newaxis, :]
    return fb.T.astype(np.float32)  # (80, 201)


class TurnDetector:
    """Acoustic VAD (ten-vad) + Semantic Endpointing (smart-turn v3 ONNX)."""

    def __init__(
        self,
        smart_turn_onnx_path: str,
        vad_hop_size: int = 256,
        vad_threshold: float = 0.5,
        smart_turn_threshold: float = 0.5,
    ) -> None:
        self.vad = TenVad(hop_size=vad_hop_size, threshold=vad_threshold)
        self.hop_size = vad_hop_size
        self.vad_threshold = vad_threshold
        self.smart_turn_threshold = smart_turn_threshold

        (
            self.ort_sess,
            self.input_name,
            self.mel_fb,
            self.hann_win,
        ) = _shared_smart_turn(smart_turn_onnx_path)

    def process_vad_frame(self, pcm_s16: np.ndarray) -> Tuple[float, int]:
        """Process exactly hop_size (256) int16 samples at 16kHz -> (prob, is_speech)."""
        prob, flag = self.vad.process(pcm_s16)
        return float(prob), int(flag)

    def _compute_whisper_mel(self, audio_f32: np.ndarray) -> np.ndarray:
        """Compute (1, 80, 800) Whisper log-mel spectrogram for last <= 8s of 16kHz audio."""
        max_samples = 8 * 16000  # 128000 samples -> 800 frames at hop 160
        if len(audio_f32) > max_samples:
            audio_f32 = audio_f32[-max_samples:]
        elif len(audio_f32) < max_samples:
            pad = np.zeros(max_samples - len(audio_f32), dtype=np.float32)
            audio_f32 = np.concatenate([pad, audio_f32])

        # Center-pad by 200 samples like WhisperFeatureExtractor
        padded = np.pad(audio_f32, (200, 200), mode="reflect")
        # Strided frames: 800 frames, length 400, hop 160
        n_frames = 800
        idx = np.arange(400)[None, :] + (np.arange(n_frames)[:, None] * 160)
        frames = padded[idx] * self.hann_win[None, :]
        spec = np.fft.rfft(frames, n=400, axis=1)
        magnitudes = (spec.real ** 2 + spec.imag ** 2).T  # (201, 800)
        mel_spec = self.mel_fb @ magnitudes  # (80, 800)
        log_spec = np.log10(np.maximum(mel_spec, 1e-10))
        log_spec = np.maximum(log_spec, log_spec.max() - 8.0)
        log_spec = (log_spec + 4.0) / 4.0
        return log_spec[np.newaxis, :, :].astype(np.float32)

    def predict_endpoint(self, audio_f32: np.ndarray) -> Tuple[bool, float]:
        """Return (is_turn_complete, probability) using smart-turn v3."""
        feats = self._compute_whisper_mel(audio_f32)
        out = self.ort_sess.run(None, {self.input_name: feats})[0]
        logit = float(np.squeeze(out))
        prob = 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, logit))))
        return prob >= self.smart_turn_threshold, prob
