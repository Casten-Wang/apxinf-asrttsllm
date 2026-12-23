"""Qwen3-TTS streaming server (ApxInf native `cuda_qwen3_tts`).

One JSON request line per connection, then raw 24 kHz mono int16 PCM frames:

    client -> {"text": "..."}\n
    server -> [u32 len][int16 pcm] * n     (len == 0 closes the utterance)

Only when TTS_COMPLETION_V1=1 and the client requests completion_v1=true,
the final zero has a four-byte trailer: Q1OK (EOS), Q1NO (no EOS), Q1ER
(error) or Q1ST (silence stop). No extra round trip or PCM format change.

Frames are written from the synthesis thread itself, so audio leaves the box
while the talker is still generating: the first frame is the earliest audio a
listener can get.

Plain blocking sockets, one request at a time, on purpose: the ApxInf
`SpeechRunner` is a PyO3 unsendable object that must stay on the thread that
created it, and a GIL-starved synthesis thread cannot drive an asyncio loop
anyway. A single-user voice assistant does not need concurrent TTS requests.
"""

from __future__ import annotations

import json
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
    os.environ.pop("APXINF_QWEN3TTS_REQ_CONTINUE", None)
    runner.speak_stream(
        "你好，我是你的语音助手，很高兴为你提供帮助。",
        lambda _chunk: None,
        max_seconds=budget_seconds("你好，我是你的语音助手，很高兴为你提供帮助。"),
    )
    os.environ.pop("APXINF_QWEN3TTS_REQ_CONTINUE", None)
    print(
        f"[q3tts] ready in {time.perf_counter() - t0:.2f}s sr={runner.sample_rate}",
        flush=True,
    )
    return runner


class GatewayCut(Exception):
    """PyO3 propagates a sink exception and stops synthesizing the request."""


class SilenceLimit:
    """Mirror the robust gateway's ordered 5 ms tests on the exact sent PCM.

    Joint68: when onset confirmation is enabled, mirror the gateway's
    confirmation rule (4 active windows in the last 10, or with fast onset
    2 active in the last 20 with the current window active).  A lone click
    must not latch ``voiced``; otherwise the worker keeps synthesizing for
    stall_ms (1200 ms) after the gateway has already aborted at abort_ms
    (440 ms), delaying the retry by ~300 ms.  Legacy mode (confirm=False)
    keeps the original first-active-window behavior byte-for-byte.
    """

    def __init__(self, threshold, abort_ms, stall_ms, confirm=False, fast=False):
        self.threshold = threshold
        self.abort_ms = abort_ms
        self.stall_ms = stall_ms
        self.confirm = bool(confirm)
        self.fast = bool(fast)
        self.voiced = False
        self.confirmed = not self.confirm
        self.checked_ms = 0
        self.onset_windows = []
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
        levels = np.sqrt(np.mean(arr * arr, axis=1))
        if not self.confirm:
            for level in levels:
                act = float(level) > self.threshold
                if act:
                    self.voiced = True
                    self.quiet_ms = 0
                else:
                    self.quiet_ms += 5
                    if self.quiet_ms >= (self.stall_ms if self.voiced else self.abort_ms):
                        raise GatewayCut("stall" if self.voiced else "no-onset")
            return
        start = 0
        if not self.confirmed:
            # Evaluate onset across the WHOLE packet before enforcing abort_ms.
            # The gateway evaluates the complete packet too, so aborting
            # mid-packet here made the worker return Q1ST while the gateway
            # confirmed on a late active window in the same packet and then
            # tail-cut/dropped the entire clause.  Deferring the abort to the
            # packet boundary keeps both sides in lockstep and lets the clause
            # complete normally instead of being dropped.
            for idx, level in enumerate(levels):
                act = float(level) > self.threshold
                self.checked_ms += 5
                self.onset_windows.append(act)
                if len(self.onset_windows) > 20:
                    self.onset_windows.pop(0)
                if sum(self.onset_windows[-10:]) >= 4 or (
                    self.fast and act and sum(self.onset_windows[-20:]) >= 2
                ):
                    self.confirmed = True
                    self.voiced = True
                    self.quiet_ms = 0
                    start = idx + 1
                    break
            if not self.confirmed:
                if self.checked_ms >= self.abort_ms:
                    raise GatewayCut("no-onset")
                return
        for level in levels[start:]:
            act = float(level) > self.threshold
            if act:
                self.quiet_ms = 0
            else:
                self.quiet_ms += 5
                if self.quiet_ms >= self.stall_ms:
                    raise GatewayCut("stall")


def read_request(conn: socket.socket):
    buf = b""
    while b"\n" not in buf and len(buf) < 1 << 20:
        chunk = conn.recv(4096)
        if not chunk:
            break
        buf += chunk
    try:
        request = json.loads(buf.split(b"\n", 1)[0] or b"{}")
    except ValueError:
        return "", None, False, None, False
    if not isinstance(request, dict) or not isinstance(request.get("text"), str):
        return "", None, False, None, False
    req_sched = request.get("window_schedule")
    if not (isinstance(req_sched, str) and len(req_sched) <= 64):
        req_sched = None
    req_cont = bool(request.get("continue_turn"))
    options = request.get("stop_silence_v1")
    limit = None
    confirm_onset = os.environ.get("TTS_CONFIRM_ONSET") == "1"
    fast_onset = os.environ.get("TTS_FAST_ONSET") == "1"
    onset_opt = request.get("onset_confirm_v1")
    if (isinstance(onset_opt, list) and len(onset_opt) == 2
            and all(type(flag) in (int, bool) for flag in onset_opt)):
        confirm_onset = bool(onset_opt[0])
        fast_onset = bool(onset_opt[1])
    if (os.environ.get("TTS_STOP_SILENCE") == "1"
            and isinstance(options, list) and len(options) == 3
            and all(type(n) in (int, float) and 0 < n <= 120000 for n in options)
            and options[0] < 1):
        limit = SilenceLimit(*options, confirm=confirm_onset, fast=fast_onset)
    completion = (os.environ.get("TTS_COMPLETION_V1") == "1"
                  and request.get("completion_v1") is True)
    return request["text"].strip(), limit, completion, req_sched, req_cont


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


def serve_one(runner, conn: socket.socket, writer=None) -> bytes:
    text, limit, completion, req_sched, req_cont = read_request(conn)
    if not text:
        return b"Q1ER" if completion else b""
    try:
        status = synthesize(
            runner, conn, writer, text, limit, req_sched=req_sched, req_cont=req_cont
        )
    except Exception as error:
        if not completion:
            raise
        print(f"[q3tts] request failed: {error!r}", flush=True)
        return b"Q1ER"
    return status if completion else b""


def synthesize(runner, conn, writer, text, limit, req_sched=None, req_cont=False) -> bytes:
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
    if req_sched is not None:
        os.environ["APXINF_QWEN3TTS_REQ_WINDOW_SCHEDULE"] = req_sched
    else:
        os.environ.pop("APXINF_QWEN3TTS_REQ_WINDOW_SCHEDULE", None)
    if req_cont:
        os.environ["APXINF_QWEN3TTS_REQ_CONTINUE"] = "1"
    else:
        os.environ.pop("APXINF_QWEN3TTS_REQ_CONTINUE", None)
    try:
        audio = runner.speak_stream(text, sink, max_seconds=budget)
    except GatewayCut as exc:
        elapsed = (time.perf_counter() - t0) * 1000
        print(f"[q3tts] gateway stop={exc} chunks={len(stamps)} total={elapsed:.1f}ms", flush=True)
        return b"Q1ST"
    finally:
        if req_sched is not None:
            os.environ.pop("APXINF_QWEN3TTS_REQ_WINDOW_SCHEDULE", None)
        os.environ.pop("APXINF_QWEN3TTS_REQ_CONTINUE", None)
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
    runner = load()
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
            trailer = serve_one(runner, conn, writer)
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
