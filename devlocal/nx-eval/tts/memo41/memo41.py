"""One serial worker, one fixed runner, one current session. No persistence."""
import hashlib
import json
import os
import re
import struct
import time
from collections import OrderedDict

import numpy as np


MAX_BYTES = 1 << 20  # includes every four-byte frame header and pending recording
MAX_SAMPLES = 6 * 24000
MAX_PACKETS = 128
IDLE_SECONDS = 90


class Memo:
    def __init__(self, runner):
        self.runner = runner
        self.secret = os.urandom(32)
        self.items = OrderedDict()
        self.clear()

    def clear(self):
        self.items.clear()
        self.size = 0
        self.scope = None
        self.deadline = 0

    def expire(self):
        if time.monotonic() >= self.deadline:
            self.clear()

    def digest(self, data):
        return hashlib.blake2b(data, key=self.secret, digest_size=32).digest()

    def reserve(self, count):
        # Exactly one in-flight attempt, so count includes its entire staging area.
        while self.size + count > MAX_BYTES:
            _, (size, _) = self.items.popitem(last=False)
            self.size -= size


class Attempt:
    """A transaction lasts only for one TCP request, through terminal write."""
    def __init__(self, memo):
        self.memo = memo
        self.source = 'bypass'
        self.marker = b''
        self.hit = None
        self.key = None
        self.pending = []
        self.size = self.samples = 0
        self.start = time.monotonic()

    def begin(self, request, runner, limit, completion, budget):
        opt = request.get('memo41')
        if not (completion and isinstance(opt, dict) and set(opt) == {'scope', 'attempt'}
                and isinstance(opt['scope'], str) and re.fullmatch('[0-9a-f]{32}', opt['scope'])
                and type(opt['attempt']) is int and opt['attempt'] >= 0):
            self.memo.clear()
            return
        self.marker = b'B'
        memo = self.memo
        memo.expire()
        scope = memo.digest(opt['scope'].encode('ascii'))
        if scope != memo.scope:
            memo.clear()
            memo.scope = scope
        memo.deadline = time.monotonic() + IDLE_SECONDS
        raw = request['text']
        if (opt['attempt'] or runner is not memo.runner or runner.sample_rate != 24000
                or limit is None or os.getenv('TTS_CONFIRM_ONSET') != '1'
                or set(request) != {'text', 'completion_v1', 'stop_silence_v1', 'memo41'}
                or not 1 <= len(raw) <= 24 or raw != raw.strip() or not raw.isprintable()
                or not any(ch.isalnum() for ch in raw) or re.search(r'[。！？!?；;.]', raw[:-1])):
            return
        # Preserve exact Unicode, punctuation, types, budget and all request parameters.
        data = json.dumps([request, budget], sort_keys=True, separators=(',', ':')).encode()
        han = len(re.findall(r'[\u3400-\u9fff]', raw))
        self.min_active_ms = 70 * han if han >= 4 else 100
        self.key = memo.digest(data)
        if self.key in memo.items:
            memo.items.move_to_end(self.key)
            self.hit = memo.items[self.key][1]
            self.source, self.marker = 'hit', b'H'
        else:
            self.source, self.marker = 'miss', b'M'

    def observe(self, sent, arr):
        if self.key is None or self.hit is not None:
            return
        self.samples += sent.size
        self.size += 4 + sent.nbytes
        if (not sent.size or self.samples > MAX_SAMPLES or self.size > MAX_BYTES
                or len(self.pending) >= MAX_PACKETS or not np.isfinite(arr).all()
                or sent.min() <= -32767 or sent.max() >= 32767):
            self.pending.clear()
            self.key = None
            return
        self.memo.reserve(self.size)
        # PcmWriter reuses its output buffer immediately on the next callback.
        self.pending.append((struct.pack('<I', sent.nbytes), sent.tobytes()))

    def replay(self, conn, limit):
        for header, data in self.hit:
            conn.sendall(header + data)
            limit.observe(np.frombuffer(data, dtype='<i2'))
        return b'Q1OK'

    def voiced(self, limit):
        if not self.pending or not limit.voiced or self.samples % 120:
            return False
        # Same 5 ms RMS and rolling 4-of-10 onset as the gateway, plus conservative
        # exclusions for very short speech and long pauses. No retained float PCM.
        recent = []
        active = quiet = elapsed = 0
        confirmed = False
        rem = b''
        for _, data in self.pending:
            buf = rem + data
            end = len(buf) // 240 * 240
            rem = buf[end:]
            frames = np.frombuffer(buf[:end], dtype='<i2').astype(np.float32).reshape(-1, 120) / 32768.0
            for level in np.sqrt(np.mean(frames * frames, axis=1)):
                on = float(level) > limit.threshold
                if on and active and quiet > 300:
                    return False
                active += int(on)
                elapsed += 5
                quiet = 0 if on else quiet + 5
                if quiet >= 600:
                    return False
                if not confirmed:
                    recent = recent[-9:] + [on]
                    confirmed = sum(recent) >= 4
                    if not confirmed and elapsed >= limit.abort_ms:
                        return False
        return confirmed and 5 * active >= self.min_active_ms

    def finish(self, status, trailer_sent, limit):
        # A successful send is only a transport check. Never infer playback, adoption
        # or history commit. Disconnects noticed by the worker cannot populate memo.
        saved = False
        if (self.source == 'miss' and self.key is not None and trailer_sent
                and status == b'Q1OK' and self.voiced(limit)):
            self.memo.items[self.key] = (self.size, tuple(self.pending))
            self.memo.size += self.size
            saved = True
        print('[memo41] source=%s saved=%d trailer_sent=%d resident_bytes=%d elapsed_ms=%.2f' % (
            self.source, saved, trailer_sent, self.memo.size, (time.monotonic() - self.start) * 1000), flush=True)
