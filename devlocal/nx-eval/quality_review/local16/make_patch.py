"""Create local16.patch for the frozen Interrupt streaming worker and gateway."""
from pathlib import Path
import difflib
import hashlib

HERE=Path(__file__).resolve().parent
BASE=HERE.parents[1]/'apps/Interrupt'
WORKER='workers/qwen3_tts_server.py'
GATEWAY='gateway/session_orchestrator.py'
HASHES={WORKER:'4909eb5ed2345925f2ba99fe1a8411c61c59e0df5d9b7637db3def16d220851c',
        GATEWAY:'baeb5a0d662248e6daacc6782c6d9a2ce6f6a4faac701ba154c01be456a5aacd'}


def replace(src,old,new):
    if src.count(old)!=1: raise ValueError('Expected unique anchor '+old)
    return src.replace(old,new)


CACHE='''# The only texts eligible for startup synthesis. No request can add entries.
_FIXED_REPLIES = (
    ("ack", "好的。"),
    ("light", "我无法控制灯，请手动开关。"),
    ("sms", "我无法发送短信，请在手机上发送。"),
    ("alarm", "我无法设置闹钟，请在手机上设置。"),
)


def _voice_identity(runner):
    return (os.getpid(), runner.sample_rate, MODEL_DIR, os.getenv("APXINF_QWEN3TTS_VOICEPACK"))


class FixedReplies:
    """One startup pass, on the thread owning SpeechRunner. Never learn from requests."""

    def __init__(self, runner):
        self.runner = runner
        self.identity = _voice_identity(runner)
        self.entries = {}

    def prepare(self, key, text, busy):
        if (key, text) not in _FIXED_REPLIES or text in self.entries:
            return
        packets = []
        size = 0
        writer = PcmWriter()
        budget = min(6.0, budget_seconds(text))

        def sink(arr):
            nonlocal size
            if busy():
                raise GatewayCut("startup-busy")
            values = np.asarray(arr, dtype=np.float32).reshape(-1)
            size += values.size
            if (not values.size or size > 24000 * budget or len(packets) >= 512
                    or not np.all(np.isfinite(values))):
                raise ValueError("invalid audio")
            # PcmWriter reuses a mutable buffer. Freeze each framed packet here.
            writer.send(target, values)

        class Target:
            def sendall(self, packet):
                packets.append(bytes(packet))

        target = Target()
        audio = self.runner.speak_stream(text, sink, max_seconds=budget)
        if busy() or audio.get("complete") is not True or not packets:
            return
        pcm = np.frombuffer(b"".join(p[4:] for p in packets), dtype="<i2")
        blocks = pcm[:pcm.size // 120 * 120].astype(np.float32).reshape(-1, 120) / 32768.0
        # Require sustained AC energy. Reject clicks, DC, clipped runs and very
        # short early EOS. The gateway still validates its own onset and tail.
        active = np.std(blocks, axis=1) > .010
        if (active.sum() * 5 < max(80, 30 * (len(text) - 1)) or
                not np.any(np.convolve(active.astype(int), np.ones(10), 'valid') >= 4) or
                np.mean(np.abs(blocks) >= .999) > .01):
            return
        guard = SilenceLimit(.010, 640, 1200)
        guard.observe(pcm)
        if guard.voiced and not busy():
            self.entries[text] = (key, tuple(packets))

    def lookup(self, runner, text, limit):
        if (os.getenv("TTS_LOCAL16") != "1" or runner is not self.runner
                or _voice_identity(runner) != self.identity or runner.sample_rate != 24000):
            return None
        item = self.entries.get(text)
        if item is not None and limit is not None:
            # Validate against the current request without touching live fallback state.
            guard = SilenceLimit(limit.threshold, limit.abort_ms, limit.stall_ms)
            for packet in item[1]:
                guard.observe(np.frombuffer(packet, dtype="<i2", offset=4))
            if not guard.voiced:
                return None
        return item


def warm_fixed(runner, server):
    if os.getenv("TTS_LOCAL16") != "1" or os.getenv("TTS_COMPLETION_V1") != "1":
        return None
    try:
        import select
        if runner.sample_rate != 24000:
            return None
        cache = FixedReplies(runner)
        deadline = time.monotonic() + 12.0

        def busy():
            return time.monotonic() >= deadline or bool(select.select([server], [], [], 0)[0])

        for key, text in _FIXED_REPLIES:
            if busy():
                break
            start = time.perf_counter()
            try:
                cache.prepare(key, text, busy)
            except Exception as exc:
                print(f"[local16] warm-skip key={key} reason={type(exc).__name__}", flush=True)
            elapsed = (time.perf_counter() - start) * 1000.0
            print(f"[local16] warm key={key} stored={text in cache.entries} model_wall_ms={elapsed:.2f}", flush=True)
        return cache
    except Exception as exc:
        print(f"[local16] disabled reason={type(exc).__name__}", flush=True)
        return None


'''


def worker(s):
    s=replace(s,'def read_request(conn: socket.socket):','def read_request(conn: socket.socket, flags=None):')
    s=replace(s,'    return request["text"].strip(), limit, completion','''    if flags is not None and completion and request.get("local16_v1") is True:
        flags["fixed"] = request["text"] == request["text"].strip()
    return request["text"].strip(), limit, completion''')
    s=replace(s,'''def serve_one(runner, conn: socket.socket, writer=None) -> bytes:
    text, limit, completion = read_request(conn)''',CACHE+'''def serve_one(runner, conn: socket.socket, writer=None, cache=None) -> bytes:
    flags = {}
    text, limit, completion = read_request(conn, flags)''')
    s=replace(s,'''    try:
        status = synthesize(runner, conn, writer, text, limit)''','''    if cache is not None and flags.get("fixed"):
        try:
            item = cache.lookup(runner, text, limit)
        except Exception as exc:
            print(f"[local16] miss reason={type(exc).__name__}", flush=True)
            item = None
        if item is not None:
            key, packets = item
            # Only a client offering local16_v1 understands this out-of-range
            # length word. Never restart synthesis after sending a PCM prefix.
            print(f"[local16] hit key={key} packets={len(packets)} tts_model_called=false", flush=True)
            conn.sendall(b"L16H")
            for packet in packets:
                conn.sendall(packet)
            return b"Q1OK"
    try:
        status = synthesize(runner, conn, writer, text, limit)''')
    s=replace(s,'    while True:\n        conn, _ = srv.accept()', '    cache = warm_fixed(runner, srv)\n    while True:\n        conn, _ = srv.accept()')
    s=replace(s,'trailer = serve_one(runner, conn, writer)','trailer = serve_one(runner, conn, writer, cache)')
    return s


PACER='''    async def _local16_packets(self, stream, sr, epoch, meta, clause):
        """Verify hits before playback. Cold responses continue streaming live."""
        buf = bytearray()
        try:
            async for pcm in stream:
                if epoch != self.epoch:
                    return
                if not meta.get("tts_cache_hit"):
                    yield pcm
                elif len(buf) + len(pcm) > sr * 2 * 6:
                    meta["error"] = "cache_size"
                    break
                else:
                    buf.extend(pcm)
        finally:
            # Drain to Q1OK and release the global serial-worker gate before
            # paced playout. Another WebSocket need not wait for our speaker.
            await stream.aclose()
        if not meta.get("tts_cache_hit") or epoch != self.epoch:
            return
        if not buf or meta.get("failed", True) or meta.get("tail_cut") or meta.get("error"):
            # A damaged transfer has not reached the client. Retry once without
            # the offer, retaining the normal live stream's own retry policy.
            print("[local16] incomplete hit, retry live", flush=True)
            meta.clear()
            await self._wait_tts_idle()
            if epoch != self.epoch:
                return
            live = self._tts_stream_clause(clause, epoch, 0, meta=meta)
            if self._edge_tts_prebuffer_ms > 0:
                live = self._edge_prebuffer_pcm(live, sr, meta)
            try:
                async for pcm in live:
                    yield pcm
            finally:
                await live.aclose()
            return
        start = time.perf_counter()
        step = sr // 10 * 2
        for pos in range(0, len(buf), step):
            frame = bytes(buf[pos:pos + step])
            # At most 250 ms ahead of nominal playback. Yield to reset/close
            # before every packet. The WS lock rechecks the epoch on write.
            due = start + (pos + len(frame)) / (2 * sr) - .250
            await asyncio.sleep(max(0.0, due - time.perf_counter()))
            if epoch != self.epoch:
                return
            yield frame

'''


def gateway(s):
    s=replace(s,'    async def _edge_prebuffer_pcm(',PACER+'    async def _edge_prebuffer_pcm(')
    s=replace(s,'''                    request = {"text": tts_text}
                    if completion:''','''                    request = {"text": tts_text}
                    meta.pop("tts_cache_hit", None)
                    if (completion and sr == 24000 and meta.get("local16") and
                            attempt == 0 and tts_text == clause):
                        request["local16_v1"] = True
                    if completion:''')
    s=replace(s,'''                        n = struct.unpack_from("<I", buf, 0)[0]
                        del buf[:4]
                        if n == 0:
                            if completion:''','''                        if (request.get("local16_v1") and not chunk_idx and
                                not meta.get("tts_cache_hit") and buf[:4] == b"L16H"):
                            del buf[:4]
                            meta["tts_cache_hit"] = True
                            continue
                        n = struct.unpack_from("<I", buf, 0)[0]
                        del buf[:4]
                        if n == 0:
                            if completion:''')
    s=replace(s,'''                clause_meta: Dict[str, Any] = {}
                if self._trace:''','''                clause_meta: Dict[str, Any] = {}
                if (local and clause_idx == 0 and clause == local[1] and robust_mode
                        and os.getenv("TTS_LOCAL16") == "1"):
                    clause_meta["local16"] = True
                if self._trace:''')
    s=replace(s,'''                            pcm_gen = self._edge_prebuffer_pcm(pcm_gen, sr, clause_meta)
                        try:
                            async for pcm in pcm_gen:
                                if stop_consumer:''','''                            pcm_gen = self._edge_prebuffer_pcm(pcm_gen, sr, clause_meta)
                        if clause_meta.get("local16"):
                            pcm_gen = self._local16_packets(pcm_gen, sr, epoch, clause_meta, clause)
                        try:
                            async for pcm in pcm_gen:
                                if stop_consumer:''')
    s=replace(s,'''                                    if awaiting_audio:
                                        metrics["tts_first_ms"] = round(first_ms, 2)''','''                                    if clause_meta.get("tts_cache_hit"):
                                        metrics.update(tts_cache_hit=True, tts_model_called=False,
                                                       tts_source="local16")
                                    if awaiting_audio:
                                        metrics["tts_first_ms"] = round(first_ms, 2)''')
    s=replace(s,'''                if robust_mode:
                    failed = bool(clause_meta.get("failed"))
                    speech_ms = self._tts_pcm_active_ms(''','''                if clause_meta.get("tts_cache_hit"):
                    clause_payload.update(tts_cache_hit=True, tts_model_called=False,
                                          tts_source="local16", tts_model_ms=None, tts_ms=None,
                                          tts_delivery_wall_ms=round(tts_ms, 2))
                if robust_mode:
                    failed = bool(clause_meta.get("failed"))
                    speech_ms = self._tts_pcm_active_ms(''')
    s=replace(s,'''                        if stop_consumer:
                            return
                        audio_bytes = b"".join(audio_parts)''','''                        if stop_consumer or (local and os.getenv("TTS_LOCAL16") == "1" and epoch != self.epoch):
                            return
                        audio_bytes = b"".join(audio_parts)''')
    s=replace(s,'''                                        + spec_log,
                                        flush=True,''','''                                        + spec_log
                                        + (" tts_cache_hit=local16 tts_model_called=false" if clause_meta.get("tts_cache_hit") else ""),
                                        flush=True,''')
    s=replace(s,'''            await clause_q.put(None)
            await tts_task

            full_reply = ''','''            await clause_q.put(None)
            if local and os.getenv("TTS_LOCAL16") == "1":
                # A completed wait_for(sock_recv) may swallow task cancellation
                # on Python 3.9. Let this owner observe cancellation first, then
                # stop and join the consumer in finally before acknowledging it.
                await asyncio.shield(tts_task)
            else:
                await tts_task

            full_reply = ''')
    s=replace(s,'''                if (os.environ.get("TTS_COMPLETION_V1") == "1"
                        and os.environ.get("TTS_HISTORY_AUDIO_NOTICE") == "1"):
                    # A completed socket wait''','''                if ((local and os.getenv("TTS_LOCAL16") == "1") or
                        (os.environ.get("TTS_COMPLETION_V1") == "1"
                         and os.environ.get("TTS_HISTORY_AUDIO_NOTICE") == "1")):
                    # A completed socket wait''')
    return s


def generate():
    diff=[]
    for name,fn in ((WORKER,worker),(GATEWAY,gateway)):
        data=(BASE/name).read_bytes()
        if hashlib.sha256(data).hexdigest()!=HASHES[name]: raise ValueError('baseline changed '+name)
        before=data.decode()
        after=fn(before)
        compile(after,name,'exec')
        diff.extend(difflib.unified_diff(before.splitlines(True),after.splitlines(True),'a/'+name,'b/'+name))
    return ''.join(diff)


if __name__=='__main__':
    (HERE/'local16.patch').write_text(generate())
