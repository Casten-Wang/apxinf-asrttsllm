"""Qwen3-TTS streaming server (ApxInf native `cuda_qwen3_tts`).

One JSON request line per connection, then raw 24 kHz mono int16 PCM frames:

    client -> {"text": "..."}\n
    server -> [u32 len][int16 pcm] * n     (len == 0 closes the utterance)

Only when TTS_COMPLETION_V1=1 and the client requests completion_v1=true,
the final zero has a four-byte trailer: Q1OK (EOS), Q1NO (no EOS), Q1ER
(error) or Q1ST (silence stop). A negotiated barge_ack_v1 replay alone
ends in Q1AC (verified EOS replay). No extra round trip or PCM format change.

Frames are written from the synthesis thread itself, so audio leaves the box
while the talker is still generating: the first frame is the earliest audio a
listener can get.

Plain blocking sockets, one request at a time, on purpose: the ApxInf
`SpeechRunner` is a PyO3 unsendable object that must stay on the thread that
created it, and a GIL-starved synthesis thread cannot drive an asyncio loop
anyway. A single-user voice assistant does not need concurrent TTS requests.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import NamedTuple
import os
import socket
import struct
import sys
import time

import numpy as np

LIB_DIR = os.environ.get("QWEN3_TTS_LIB_DIR", "/tmp/q3t")
MODEL_DIR = os.environ.get(
    "APXINF_TTS_MODEL_DIR",
    os.environ.get(
        "QWEN3_TTS_MODEL_DIR",
        "/home/wwxq/Projects/users/wangchaofan/qwen3-tts/models/Qwen3-TTS-12Hz-1.7B-Base",
    ),
)
HOST = os.environ.get("QWEN3_TTS_HOST", "127.0.0.1")
PORT = int(os.environ.get("QWEN3_TTS_PORT", "8104"))
MAX_SECONDS = float(os.environ.get("QWEN3_TTS_MAX_SECONDS", "20.0"))


def load():
    if LIB_DIR and LIB_DIR not in sys.path:
        sys.path.insert(0, LIB_DIR)
    import apxinf_py

    t0 = time.perf_counter()
    runner = apxinf_py.SpeechRunner.from_pretrained(
        MODEL_DIR, device="cuda:0", model_name="cuda_qwen3_tts"
    )
    # One warm pass through the *streaming* path: resident weights, decoder
    # DRAM, talker/predictor graphs, and the {4,16,48} codec graph buckets the
    # server actually replays. The old warmup used non-streaming `speak`,
    # which captures the 96-frame codec bucket with a private ~1.25 GB arena
    # that is never used in production and is evicted only by the first real
    # request. The warmup text is long enough to cross the 30-frame window
    # that lands in the 48-frame bucket with STREAM_FRAMES=2 / MAX_WINDOW=16.
    runner.speak_stream(
        "你好，我是你的语音助手，很高兴为你提供帮助。",
        lambda _chunk: None,
        max_seconds=budget_seconds("你好，我是你的语音助手，很高兴为你提供帮助。"),
    )
    print(
        f"[q3tts] ready in {time.perf_counter() - t0:.2f}s sr={runner.sample_rate}",
        flush=True,
    )
    return runner


class GatewayCut(Exception):
    """PyO3 propagates a sink exception and stops synthesizing the request."""


class SilenceLimit:
    """Mirror the robust gateway's ordered 5 ms tests on the exact sent PCM."""

    def __init__(self, threshold, abort_ms, stall_ms):
        self.threshold = threshold
        self.abort_ms = abort_ms
        self.stall_ms = stall_ms
        self.voiced = False
        self.quiet_ms = 0
        self.rem = np.empty(0, dtype="<i2")

    def observe(self, pcm):
        if self.rem.size:
            pcm = np.concatenate((self.rem, pcm))
        end = pcm.size // 120 * 120
        self.rem = pcm[end:].copy()  # writer may reuse its buffer
        if not end:
            return
        arr = pcm[:end].astype(np.float32).reshape(-1, 120) * (1.0 / 32768.0)
        for level in np.sqrt(np.mean(arr * arr, axis=1)):
            if float(level) > self.threshold:
                self.voiced = True
                self.quiet_ms = 0
            else:
                self.quiet_ms += 5
                if self.quiet_ms >= (self.stall_ms if self.voiced else self.abort_ms):
                    raise GatewayCut("stall" if self.voiced else "no-onset")


def read_request(conn: socket.socket, offer=None):
    buf = b""
    while b"\n" not in buf and len(buf) < 1 << 20:
        chunk = conn.recv(4096)
        if not chunk:
            break
        buf += chunk
    try:
        request = json.loads(buf.split(b"\n", 1)[0] or b"{}")
    except ValueError:
        return "", None, False
    if not isinstance(request, dict) or not isinstance(request.get("text"), str):
        return "", None, False
    options = request.get("stop_silence_v1")
    limit = None
    if (os.environ.get("TTS_STOP_SILENCE") == "1"
            and isinstance(options, list) and len(options) == 3
            and all(type(n) in (int, float) and 0 < n <= 120000 for n in options)
            and options[0] < 1):
        limit = SilenceLimit(*options)
    completion = (os.environ.get("TTS_COMPLETION_V1") == "1"
                  and request.get("completion_v1") is True)
    if (offer is not None and completion and limit and request['text'] == ACK_TEXT
            and set(request) == {'text', 'completion_v1', 'stop_silence_v1', 'barge_ack_v1'}
            and options == [0.01, 640, 1200]):
        offer['key'] = request['barge_ack_v1']
    return request["text"].strip(), limit, completion


def budget_seconds(text: str) -> float:
    """Upper bound on audio for one clause.

    Found on orin1: the talker sometimes misses EOS on certain short fragments
    ('抱歉' and '抱歉，' are reproducible) and streams ~19 s of chatter for a
    2-char input, i.e. ~9.6 s of audio per character against a normal 0.15-0.22.
    The gateway then keeps playing that garbage and the turn never ends.

    A hard `MAX_SECONDS` cap does not help because 19 s < 20 s. Bound it by the
    expected speaking time instead: Mandarin runs ~0.2 s/char, so 0.6 s/char is
    3x headroom, plus 1 s for prosody. Clauses long enough to matter (>=20 chars)
    are unaffected because they hit MAX_SECONDS first.
    """
    chars = len(text.strip())
    return min(MAX_SECONDS, 1.0 + 0.6 * chars)


class PcmWriter:
    """One reusable packet buffer per synchronous worker. sendall finishes before reuse."""

    def __init__(self, samples=3 * 1920):
        self._reserve(samples)

    def _reserve(self, samples):
        self.scratch = np.empty(samples, dtype=np.float32)
        self.packet = bytearray(4 + 2 * samples)
        self.payload = np.frombuffer(self.packet, dtype="<i2", offset=4)

    def send(self, conn, arr):
        values = np.asarray(arr, dtype=np.float32).reshape(-1)
        n = values.size
        if n > self.scratch.size:
            self._reserve(n)
        clipped = self.scratch[:n]
        np.clip(values, -1.0, 1.0, out=clipped)
        np.multiply(clipped, np.float32(32767.0), out=self.payload[:n], casting="unsafe")
        struct.pack_into("<I", self.packet, 0, 2 * n)
        conn.sendall(memoryview(self.packet)[:4 + 2 * n])
        return self.payload[:n]


ACK_TEXT = '好的。'


class WarmAck(NamedTuple):
    runner: object
    identity: tuple
    packets: tuple


def ack_identity():
    """Snapshot the configured worker and voice pack before loading the model."""
    if not all(os.getenv(k) == '1' for k in (
            'TTS_BARGE_ACK_WARM', 'GW_BARGE_REPLY', 'TTS_ROBUST_STREAM',
            'TTS_CONFIRM_ONSET', 'TTS_STOP_SILENCE', 'TTS_COMPLETION_V1')):
        return None
    values = [os.getenv(k) for k in ('APXINF_QWEN3TTS_VOICEPACK', 'APXINF_TTS_MODEL_DIR',
                                    'QWEN3_TTS_LIB_DIR', 'RUN_DIR')]
    if not all(values) or os.getenv('TTS_STREAM_SR') != '24000' or HOST != '127.0.0.1':
        return None
    try:
        root = Path(values[0]).resolve(strict=True)
        # The newer fixed VoicePack also loads tts_eos.bf16. Snapshot every
        # file so either loader invalidates on replacement or addition.
        files = []
        for path in root.iterdir():
            if len(files) >= 64 or not path.is_file():
                return None
            files.append(path)
        required = {'ref_ids.i32', 'codec_pad_bos.bf16', 'ref_codec.bf16', 'prefix.bf16', 'tts_pad.bf16'}
        if not required.issubset({p.name for p in files}):
            return None
        stamps = []
        for path in sorted(files):
            st = path.stat()
            stamps.append((str(path), st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns))
        return (hashlib.sha256(json.dumps(values).encode()).hexdigest(), tuple(stamps))
    except (OSError, RuntimeError, ValueError):
        return None


def validate_ack(pcm):
    # 5 ms windows on the exact int16 bytes the gateway will receive. These
    # checks reject gross failures, they cannot certify the spoken content.
    if not 240 * 24 <= pcm.size <= 900 * 24 or pcm.size % 120:
        return False
    windows = pcm.astype(np.float32).reshape(-1, 120) / 32768.0
    active = np.flatnonzero(np.sqrt(np.mean(windows * windows, axis=1)) > 0.010)
    return bool(active.size >= 36 and active[0] <= 40 and active[3] - active[0] < 10
                and len(windows) - active[-1] - 1 <= 36 and np.max(np.diff(active)) <= 37)


def warm_ack(runner, identity):
    if identity is None or identity != ack_identity() or getattr(runner, 'sample_rate', None) != 24000:
        return None
    start = time.perf_counter()
    packets = []
    samples = 0
    writer = PcmWriter()

    class Capture:
        def sendall(self, packet):
            # Never retain the mutable packet scratch from PcmWriter.
            packets.append(bytes(packet))

    capture = Capture()

    def collect(chunk):
        nonlocal samples
        arr = np.asarray(chunk, dtype=np.float32).reshape(-1)
        samples += arr.size
        if (not arr.size or samples > 900 * 24 or len(packets) >= 16
                or not np.isfinite(arr).all() or np.max(np.abs(arr)) >= 1):
            raise ValueError('bad warm PCM')
        writer.send(capture, arr)

    try:
        result = runner.speak_stream(ACK_TEXT, collect, max_seconds=budget_seconds(ACK_TEXT))
        pcm = np.frombuffer(b''.join(p[4:] for p in packets), dtype='<i2')
        if (result.get('complete') is not True or samples != pcm.size or not validate_ack(pcm)
                or identity != ack_identity()):
            raise ValueError('incomplete or unverified warm ACK')
    except Exception as exc:
        print(f'[q3tts-ack] disabled reason={type(exc).__name__} samples={samples} '
              f'packets={len(packets)} warm_ms={(time.perf_counter() - start)*1000:.1f}', flush=True)
        return None
    print(f'[q3tts-ack] ready audio_ms={samples / 24:.1f} packets={len(packets)} '
          f'warm_ms={(time.perf_counter() - start)*1000:.1f}', flush=True)
    return WarmAck(runner, identity, tuple(packets))


def serve_one(runner, conn: socket.socket, writer=None, ack=None) -> bytes:
    offer = {} if ack is not None else None
    text, limit, completion = read_request(conn, offer)
    if not text:
        return b"Q1ER" if completion else b""
    try:
        if (offer and offer['key'] == ack.identity[0] and runner is ack.runner
                and runner.sample_rate == 24000 and ack_identity() == ack.identity):
            # A fresh SilenceLimit and cursor for every request. Never restart
            # synthesis after a write failure, which could duplicate a prefix.
            for packet in ack.packets:
                conn.sendall(packet)
                try:
                    limit.observe(np.frombuffer(packet, dtype='<i2', offset=4))
                except GatewayCut:
                    return b'Q1ST'
            return b'Q1AC'
        status = synthesize(runner, conn, writer, text, limit)
    except Exception as error:
        if not completion:
            raise
        print(f"[q3tts] request failed: {error!r}", flush=True)
        return b"Q1ER"
    return status if completion else b""


def synthesize(runner, conn, writer, text, limit) -> bytes:
    stamps = []
    t0 = time.perf_counter()

    def sink(arr):
        if writer is not None:
            sent = writer.send(conn, arr)
        else:
            pcm = np.clip(np.asarray(arr, dtype=np.float32), -1.0, 1.0)
            data = (pcm * 32767.0).astype(np.int16).tobytes()
            conn.sendall(struct.pack("<I", len(data)) + data)
            if limit is not None:
                sent = np.frombuffer(data, dtype="<i2")
        stamps.append(time.perf_counter() - t0)
        if limit is not None:
            # Send the complete triggering packet first. The gateway independently
            # applies its own normal retry / tail-cut policy to that same packet.
            limit.observe(sent)

    budget = budget_seconds(text)
    try:
        audio = runner.speak_stream(text, sink, max_seconds=budget)
    except GatewayCut as exc:
        elapsed = (time.perf_counter() - t0) * 1000
        print(f"[q3tts] gateway stop={exc} chunks={len(stamps)} total={elapsed:.1f}ms", flush=True)
        return b"Q1ST"
    total = time.perf_counter() - t0
    if not audio.get("complete"):
        print(
            "[q3tts] WARNING no EOS: text=%r chars=%d budget=%.1fs audio=%.2fs "
            "-> truncated (runaway guard)" % (text[:24], len(text), budget, total),
            flush=True,
        )
    print(
        "[q3tts] text=%r chunks=%d first=%.1fms total=%.1fms complete=%s"
        % (
            text[:24],
            len(stamps),
            stamps[0] * 1e3 if stamps else float("nan"),
            total * 1e3,
            audio.get("complete"),
        ),
        flush=True,
    )
    return b"Q1OK" if audio.get("complete") else b"Q1NO"


def main() -> None:
    writer = PcmWriter() if os.environ.get("QWEN3_TTS_REUSE_PCM") == "1" else None
    identity = ack_identity()
    runner = load()
    ack = warm_ack(runner, identity)
    if os.getenv('TTS_BARGE_ACK_WARM') == '1' and ack is None:
        print('[q3tts-ack] unavailable, using normal streaming', flush=True)
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((HOST, PORT))
    srv.listen(8)
    print(f"[q3tts] listening on {HOST}:{PORT}", flush=True)
    while True:
        conn, _ = srv.accept()
        # Frames are small (one codec window) and written back-to-back from the
        # synthesis thread; keep Nagle/delayed-ACK from adding up to ~40 ms to
        # the first (and every small) PCM frame.
        try:
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        conn.settimeout(120.0)
        trailer = b""
        try:
            trailer = serve_one(runner, conn, writer, ack)
        except Exception as error:  # keep serving after a bad request
            print(f"[q3tts] request failed: {error!r}", flush=True)
        finally:
            try:
                conn.sendall(struct.pack("<I", 0) + trailer)
            except OSError:
                pass
            try:
                conn.close()
            except OSError:
                pass


if __name__ == "__main__":
    main()
