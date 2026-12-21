"""Pure pacing helpers for Joint68.

These helpers are side-effect free (apart from their own state) so they can be
unit-tested and replayed offline without importing the full gateway.
"""

from __future__ import annotations

from typing import Optional


class JitterPrebuffer:
    """Initial audio reserve policy.

    Legacy mode (jitter_target_ms <= 0):
        release as soon as ``legacy_prebuffer_ms`` of PCM is buffered.
        This is byte-for-byte the old EDGE_TTS_PREBUFFER_MS behaviour.

    Adaptive jitter mode (jitter_target_ms > 0):
        release once ``buffered_ms + waited_ms >= jitter_target_ms`` where
        ``waited_ms`` is wall time since the first PCM arrived.  Equivalently,
        the first packet is delayed by at most ``jitter_target_ms - B0`` ms,
        and when playback starts the producer has at least ``jitter_target_ms``
        of wall-clock headroom relative to the first chunk arrival.  This fixes
        sub-frame worker cadence jitter (e.g. 160 ms PCM produced every
        ~161-169 ms) without waiting for a full extra 240 ms chunk when the
        first yield is shorter than the legacy threshold.
    """

    def __init__(
        self,
        sr: int,
        jitter_target_ms: float = 0.0,
        legacy_prebuffer_ms: float = 0.0,
    ) -> None:
        self.sr = max(1, int(sr))
        self.jitter_target_ms = max(0.0, float(jitter_target_ms or 0.0))
        self.legacy_prebuffer_ms = max(0.0, float(legacy_prebuffer_ms or 0.0))
        self.buf = bytearray()
        self.first_ts: Optional[float] = None
        self.clause_idx: int = -1
        self.sr_in_buf: int = self.sr

    @property
    def enabled(self) -> bool:
        return self.jitter_target_ms > 0.0 or self.legacy_prebuffer_ms > 0.0

    def reset(self) -> None:
        self.buf.clear()
        self.first_ts = None
        self.clause_idx = -1

    def _bytes_per_ms(self, sr: Optional[int] = None) -> float:
        return (sr or self.sr_in_buf) * 2.0 / 1000.0

    def add(self, pcm: bytes, clause_idx: int, sr: int, now: float) -> bool:
        """Append PCM; return True when the buffer should be flushed now."""
        if not pcm:
            return False
        if self.buf and (clause_idx != self.clause_idx or sr != self.sr_in_buf):
            # Different clause / rate: flush the previous buffer first.
            return True
        if not self.buf:
            self.first_ts = now
            self.clause_idx = clause_idx
            self.sr_in_buf = sr
        self.buf.extend(pcm)
        return self.ready(now)

    def buffered_ms(self) -> float:
        if not self.buf:
            return 0.0
        return len(self.buf) / self._bytes_per_ms()

    def waited_ms(self, now: float) -> float:
        if self.first_ts is None:
            return 0.0
        return max(0.0, (now - self.first_ts) * 1000.0)

    def ready(self, now: float) -> bool:
        if not self.buf:
            return False
        if self.jitter_target_ms > 0.0:
            return self.waited_ms(now) + self.buffered_ms() >= self.jitter_target_ms - 1e-9
        need = int(self.legacy_prebuffer_ms / 1000.0 * self.sr_in_buf) * 2
        return len(self.buf) >= need

    def deadline(self, now: float) -> Optional[float]:
        """Wall-clock time at which ``ready`` becomes True without new PCM."""
        if not self.buf or self.jitter_target_ms <= 0.0:
            return None
        if self.ready(now):
            return now
        if self.first_ts is None:
            return None
        buf_ms = self.buffered_ms()
        return self.first_ts + max(0.0, self.jitter_target_ms - buf_ms) / 1000.0

    def pop(self) -> bytes:
        out = bytes(self.buf)
        self.buf.clear()
        return out


class PlayoutTracker:
    """Mirror the harness/client sequential playback clock.

    The client starts each packet at max(arrival, previous_end); an epoch change
    or a drained queue resets the reference.  Lead is the amount of already
    transmitted audio still waiting to be played at ``now``.  It is used to
    resume a paused LLM early once enough playout cushion exists to cover the
    next clause's generation latency.
    """

    def __init__(self) -> None:
        self.epoch: Optional[int] = None
        self.end: float = 0.0

    def reset(self) -> None:
        self.epoch = None
        self.end = 0.0

    def add(self, pcm_bytes: bytes, sr: int, epoch: int, now: float) -> float:
        dur = len(pcm_bytes) / 2.0 / max(1, int(sr))
        if epoch != self.epoch:
            self.epoch = epoch
            begin = now
        else:
            begin = now if self.end < now else self.end
        self.end = begin + dur
        return (self.end - now) * 1000.0

    def lead_ms(self, now: float) -> float:
        return max(0.0, (self.end - now) * 1000.0)
