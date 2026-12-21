"""Per VoiceSession, volatile punctuation preferences. No audio, text or model state stored."""
import asyncio
import hashlib
import json
import os
import time
from collections import OrderedDict


LIMIT = 32
TTL = 90.0
SUFFIXES = ('。，。', '，。', '。', '！', '？', '!', '?')


def stem(text):
    for suffix in SUFFIXES:
        if text.endswith(suffix):
            core = text[:-len(suffix)]
            if core and any(c.isalnum() for c in core):
                return core
    return None


def settings():
    return sorted((k, v) for k, v in os.environ.items() if k.startswith(
        ('TTS_', 'QWEN3_TTS_', 'APXINF_TTS_', 'APXINF_QWEN3TTS_')))


def create():
    return Hints() if os.getenv('TTS_HINT42') == '1' else None


class Meta(dict):
    # Private proposal never goes into JSON metadata or a client event.
    pending = None


class Hints:
    def __init__(self):
        self.key = os.urandom(32)
        self.items = OrderedDict()

    def expire(self, now):
        for key, (_, deadline) in list(self.items.items()):
            if now >= deadline:
                del self.items[key]

    def begin(self, clause, candidates, config, meta):
        now = time.monotonic()
        self.expire(now)
        stats = meta['hint42'] = dict(state='bypass', first_index=0, silent=0, proposed=False)
        enabled = all(os.getenv(k) == '1' for k in (
            'TTS_HINT42', 'TTS_CONFIRM_ONSET', 'TTS_COMPLETION_V1', 'TTS_STOP_SILENCE',
            'TTS_ROBUST_STREAM', 'TTS_HISTORY_AUDIO_NOTICE'))
        if (not enabled or config[2] != 24000 or not 2 <= len(candidates) <= 10
                or len(set(candidates)) != len(candidates)):
            return None
        core = stem(candidates[0])
        variants = 0
        for text in candidates:
            if not core or stem(text) != core:
                break
            variants += 1
        if variants < 2:
            return None
        data = json.dumps([clause, candidates, config, settings()], separators=(',', ':')).encode()
        digest = hashlib.blake2b(data, key=self.key, digest_size=32).digest()
        previous = self.items.get(digest)
        first = previous[0] if previous else 0
        stats.update(state='promoted' if first else 'cold', first_index=first)
        return Trial(self, digest, first, previous, variants, now + TTL, stats)


class Trial:
    def __init__(self, owner, digest, first, previous, variants, deadline, stats):
        self.owner, self.digest, self.first, self.previous = owner, digest, first, previous
        self.variants, self.deadline, self.stats = variants, deadline, stats
        self.clean = True

    def ordered(self, candidates):
        i = self.first
        return [candidates[i], *candidates[:i], *candidates[i+1:]]

    def failed(self, attempt, silent):
        if silent:
            self.stats['silent'] += 1
        self.clean = self.clean and silent
        if self.first and not attempt:
            self.invalidate()

    def invalidate(self):
        # A failed preferred attempt must fall back to the original order next time.
        if self.first and self.owner.items.get(self.digest) is self.previous:
            del self.owner.items[self.digest]

    def finish(self, meta, attempt, good):
        if not good:
            self.invalidate()
        elif not self.first and self.clean and 0 < attempt < self.variants:
            self.stats['proposed'] = True
            if isinstance(meta, Meta):
                meta.pending = (self.owner, self.digest, attempt, self.deadline)


def fields(meta):
    return {'hint42': meta['hint42']} if 'hint42' in meta else {}


def stage(pending, proposal):
    if proposal:
        pending.append(proposal)
        del pending[:-LIMIT]


def publish(session, pending, epoch):
    # Invoked synchronously only after F32's existing whole-turn commit checks.
    hints = getattr(session, '_hint42', None)
    if (not hints or not pending or session.epoch != epoch
            or getattr(asyncio.current_task(), 'cancelling', lambda: 0)()):
        return
    now = time.monotonic()
    hints.expire(now)
    learned = 0
    for owner, digest, index, deadline in pending:
        if owner is not hints or now >= deadline:
            continue
        hints.items[digest] = (index, deadline)
        hints.items.move_to_end(digest)
        if len(hints.items) > LIMIT:
            hints.items.popitem(last=False)
        learned += 1
    print('[hint42] learned=%d resident=%d' % (learned, len(hints.items)), flush=True)


async def stopped(loop, sock, buf):
    # The gateway normally breaks at its silence limit before reading Q1ST.
    # Require a complete positive stop frame. Never turn a broken pipe into evidence.
    async def read_tail():
        while len(buf) < 8:
            chunk = await loop.sock_recv(sock, 8 - len(buf))
            if not chunk:
                break
            buf.extend(chunk)
        return buf == bytes(4) + b'Q1ST'
    try:
        return await asyncio.wait_for(read_tail(), timeout=.025)
    except (OSError, asyncio.TimeoutError):
        return False
