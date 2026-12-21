from __future__ import annotations

import asyncio
import base64
import json
import os
import socket
import struct
import time
from typing import Any, Dict, List, Optional

import httpx
import numpy as np
import signal
from fastapi import WebSocket

from clause_splitter import AdaptiveClauseSplitter
from turn_detector import TurnDetector


DEFAULT_SYSTEM_PROMPT = (
    "你是基于 ApxInf 推理引擎的实时全双工语音助手。请用自然、口语化、简明扼要的中文回答，"
    "不要使用 Markdown 标记、项目符号或过长段落，适合直接朗读。"
)



# --- Qwen3-TTS streaming socket client -------------------------------------


def _recv_exact(sock, n: int):
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


class VoiceSession:
    """Per-connection full-duplex voice pipeline orchestrator."""

    def __init__(
        self,
        ws: WebSocket,
        turn_detector: TurnDetector,
        asr_url: str,
        llm_url: str,
        tts_url: str,
        system_prompt: str = DEFAULT_SYSTEM_PROMPT,
    ) -> None:
        self.ws = ws
        self.td = turn_detector
        self.asr_url = asr_url.rstrip("/")
        self.llm_url = llm_url.rstrip("/")
        self.tts_url = tts_url.rstrip("/")
        stream = os.environ.get("TTS_STREAM_ADDR", "").strip()
        self.tts_stream_addr = stream or None
        self.tts_stream_sr = int(os.environ.get("TTS_STREAM_SR", "24000"))
        if self.tts_stream_addr:
            host, port = self.tts_stream_addr.rsplit(":", 1)
            self._tts_stream_host = host
            self._tts_stream_port = int(port)
        self.system_prompt = system_prompt

        self.epoch: int = 0
        self.state: str = "idle"  # idle | listening | thinking | speaking
        self.history: List[Dict[str, str]] = [{"role": "system", "content": self.system_prompt}]

        self._pcm_tail = np.zeros(0, dtype=np.int16)
        self._speech_buf: List[np.ndarray] = []
        self._in_speech = False
        self._speech_frames = 0
        self._silence_frames = 0
        self._speech_start_ts = 0.0
        self._last_smart_turn_ts = 0.0

        self._active_task: Optional[asyncio.Task[None]] = None
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=5.0))
        self._ws_lock = asyncio.Lock()

        # Tuning parameters (16ms per 256-sample frame @ 16kHz)
        self.vad_onset_frames = int(os.environ.get("VAD_ONSET_FRAMES", "4"))       # ~64 ms
        self.vad_hangover_frames = int(os.environ.get("VAD_HANGOVER_FRAMES", "18"))  # ~288 ms
        self.max_wait_frames = int(os.environ.get("VAD_MAX_WAIT_FRAMES", "62"))    # ~1000 ms
        # Qwen3-ASR accepts at most 30 s per request. Finalize before that so a
        # continuous speaker/noise source cannot grow _speech_buf unbounded or
        # make the ASR request fail with a length error.
        self.max_speech_frames = max(
            1,
            int(
                float(os.environ.get("VAD_MAX_SPEECH_SECONDS", "28"))
                * 16000.0
                / max(1, self.td.hop_size)
            ),
        )
        self.smart_turn_cooldown_s = 0.25
        # Start ASR the moment the speaker goes quiet instead of after the whole
        # hangover: the buffer only grows by trailing silence before the turn is
        # finalized, so the transcript is the same one the turn would produce.
        self.spec_asr_frames = int(os.environ.get("VAD_SPEC_ASR_FRAMES", "2"))
        self.early_turn = os.environ.get("VAD_EARLY_TURN", "0") == "1"
        self.early_turn_p = float(os.environ.get("VAD_EARLY_TURN_P", "0.6"))
        # Optional A/B: freeze the LLM process while the first clause is being
        # synthesized, so TTS owns the GPU for those ~200 ms.
        self.llm_stop_path = os.environ.get("LLM_PID_FILE", "").strip()
        if os.environ.get("LLM_STOP_DURING_TTS", "0") != "1":
            self.llm_stop_path = ""
        self._llm_paused = False
        self._llm_watchdog: Any = None
        self._last_chunk_ts: float = 0.0
        self._spec_task: Optional[asyncio.Task[Any]] = None
        self._endpoint_task: Optional[asyncio.Task[Any]] = None
        self._endpoint_complete: Optional[bool] = None
        self._endpoint_p: float = 0.0

    async def close(self) -> None:
        await self._cancel_active(reason="close")
        # Never leave the LLM SIGSTOPped if the client disconnects while a
        # first-clause TTS request holds the pause.
        self._resume_llm()
        self._drop_spec()
        await self._client.aclose()

    async def send_json(self, payload: Dict[str, Any]) -> None:
        async with self._ws_lock:
            try:
                await self.ws.send_text(json.dumps(payload, ensure_ascii=False))
            except Exception:
                pass

    async def send_audio(self, pcm_bytes: bytes, sample_rate: int, epoch: int, clause_idx: int) -> None:
        async with self._ws_lock:
            try:
                # 8-byte header: [epoch: u32][sample_rate: u32] + s16le PCM
                header = np.array([epoch, sample_rate], dtype=np.uint32).tobytes()
                await self.ws.send_bytes(header + pcm_bytes)
            except Exception:
                pass

    async def _set_state(self, new_state: str, **extra: Any) -> None:
        self.state = new_state
        await self.send_json({"type": "state", "state": new_state, "epoch": self.epoch, **extra})

    async def _cancel_active(self, reason: str) -> None:
        had_active = bool(self._active_task and not self._active_task.done())
        if had_active:
            self._active_task.cancel()
            try:
                await self._active_task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
        self._active_task = None
        if had_active:
            await self.send_json({"type": "barge_in", "epoch": self.epoch, "reason": reason})

    async def handle_control(self, msg: Dict[str, Any]) -> None:
        mtype = msg.get("type")
        if mtype == "reset":
            self.epoch += 1
            await self._cancel_active("reset")
            self.history = [{"role": "system", "content": self.system_prompt}]
            self._reset_vad_buffers()
            await self._set_state("idle")
        elif mtype == "barge_in":
            self.epoch += 1
            await self._cancel_active("client_barge_in")
            await self._set_state("listening")
        elif mtype == "text_turn":
            # Direct text input (useful for CLI/web text fallback or debugging)
            text = (msg.get("text") or "").strip()
            if text:
                self.epoch += 1
                await self._cancel_active("new_text_turn")
                my_epoch = self.epoch
                self._active_task = asyncio.create_task(
                    self._run_text_turn_guarded(text, my_epoch, time.perf_counter())
                )
        elif mtype == "end_of_speech":
            # Explicit push-to-talk release / benchmark utterance boundary
            if self._speech_buf:
                await self._finalize_user_turn(trigger="explicit_eos")

    def _pause_llm(self) -> bool:
        """SIGSTOP the LLM so the first TTS window runs without contention."""
        if not self.llm_stop_path or self._llm_paused:
            return False
        try:
            with open(self.llm_stop_path) as fh:
                pid = int(fh.read().strip())
            os.kill(pid, signal.SIGSTOP)
            self._llm_paused = True
            # Watchdog: never leave the LLM stopped if the clause dies early.
            self._llm_watchdog = asyncio.get_running_loop().call_later(
                2.0, self._resume_llm
            )
            return True
        except Exception:
            return False

    def _resume_llm(self) -> None:
        if self._llm_watchdog is not None:
            self._llm_watchdog.cancel()
            self._llm_watchdog = None
        if not self._llm_paused:
            return
        self._llm_paused = False
        try:
            with open(self.llm_stop_path) as fh:
                pid = int(fh.read().strip())
            os.kill(pid, signal.SIGCONT)
        except Exception:
            pass

    def _drop_spec(self) -> None:
        if self._spec_task is not None:
            self._spec_task.cancel()
        self._spec_task = None
        if self._endpoint_task is not None:
            self._endpoint_task.cancel()
        self._endpoint_task = None
        self._endpoint_complete = None
        self._endpoint_p = 0.0

    async def _spec_asr(self, audio_s16: np.ndarray) -> Optional[Dict[str, Any]]:
        try:
            b64_pcm = base64.b64encode(audio_s16.tobytes()).decode("ascii")
            t0 = time.perf_counter()
            resp = await self._client.post(
                f"{self.asr_url}/transcribe",
                json={"pcm_s16le_b64": b64_pcm, "sample_rate": 16000},
            )
            resp.raise_for_status()
            data = resp.json()
            data["spec_asr_wall_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
            return data
        except asyncio.CancelledError:
            raise
        except Exception:
            return None

    async def _predict_endpoint(self, audio_f32: np.ndarray) -> None:
        try:
            complete, prob = await asyncio.get_running_loop().run_in_executor(
                None, self.td.predict_endpoint, audio_f32
            )
            self._endpoint_complete = bool(complete)
            self._endpoint_p = float(prob)
        except asyncio.CancelledError:
            raise
        except Exception:
            self._endpoint_complete = None

    def _launch_spec(self) -> None:
        if not self._speech_buf:
            return
        audio_s16 = np.concatenate(self._speech_buf)
        if len(audio_s16) < 3200:
            return
        if self._spec_task is None:
            self._spec_task = asyncio.create_task(self._spec_asr(audio_s16))
        if self.early_turn and self._endpoint_task is None:
            self._endpoint_task = asyncio.create_task(
                self._predict_endpoint(audio_s16.astype(np.float32) / 32768.0)
            )

    def _reset_vad_buffers(self) -> None:
        self._speech_buf.clear()
        self._in_speech = False
        self._speech_frames = 0
        self._silence_frames = 0

    async def handle_pcm_chunk(self, pcm_bytes: bytes) -> None:
        """Ingest raw 16kHz s16le mono PCM bytes from browser/client."""
        if not pcm_bytes:
            return
        chunk = np.frombuffer(pcm_bytes, dtype=np.int16)
        self._last_chunk_ts = time.perf_counter()
        if len(self._pcm_tail) > 0:
            samples = np.concatenate([self._pcm_tail, chunk])
        else:
            samples = chunk

        hop = self.td.hop_size
        offset = 0
        while offset + hop <= len(samples):
            frame = samples[offset : offset + hop]
            offset += hop
            await self._process_frame(frame)

        self._pcm_tail = samples[offset:].copy()

    async def _process_frame(self, frame_s16: np.ndarray) -> None:
        prob, is_speech = self.td.process_vad_frame(frame_s16)

        if is_speech:
            if self._silence_frames:
                # Speech came back: the speculative transcript was cut short.
                self._drop_spec()
            self._silence_frames = 0
            self._speech_frames += 1
            self._speech_buf.append(frame_s16)

            if not self._in_speech and self._speech_frames >= self.vad_onset_frames:
                self._in_speech = True
                self._speech_start_ts = time.perf_counter()
                # Barge-in if assistant is currently thinking or speaking
                if self.state in ("thinking", "speaking"):
                    self.epoch += 1
                    await self._cancel_active("speech_barge_in")
                await self._set_state("listening", vad_prob=round(prob, 3))
            if self._speech_frames >= self.max_speech_frames:
                await self._finalize_user_turn(trigger="max_speech_len")
                return
        else:
            if self._in_speech:
                self._speech_buf.append(frame_s16)
                self._silence_frames += 1

                if (
                    self.spec_asr_frames > 0
                    and self._silence_frames >= self.spec_asr_frames
                    and self.state not in ("speaking", "thinking")
                ):
                    self._launch_spec()

                if (
                    self.early_turn
                    and self._endpoint_complete
                    and self._endpoint_p >= self.early_turn_p
                ):
                    await self._finalize_user_turn(
                        trigger=f"smart_turn(p={self._endpoint_p:.2f})"
                    )
                    return

                if self._silence_frames >= self.vad_hangover_frames:
                    if self._silence_frames >= self.max_wait_frames:
                        await self._finalize_user_turn(trigger="max_wait_timeout")
                        return
                    await self._finalize_user_turn(trigger="vad_hangover")
                    return
            else:
                # Keep small pre-roll of 4 frames (~64ms) before speech onset
                self._speech_frames = 0
                self._speech_buf.append(frame_s16)
                if len(self._speech_buf) > 4:
                    self._speech_buf.pop(0)

    async def _finalize_user_turn(self, trigger: str) -> None:
        if not self._speech_buf:
            self._drop_spec()
            self._reset_vad_buffers()
            return
        audio_s16 = np.concatenate(self._speech_buf)
        spec_task, self._spec_task = self._spec_task, None
        self._drop_spec()
        self._reset_vad_buffers()

        # Ignore tiny blips < 200ms
        if len(audio_s16) < 3200:
            await self._set_state("idle")
            return

        self.epoch += 1
        my_epoch = self.epoch
        await self._cancel_active("new_turn")
        t_turn_end = time.perf_counter()
        if self._last_chunk_ts:
            print(
                "[gw] turn_end lag=%.1fms trigger=%s speech=%.2fs"
                % (
                    (t_turn_end - self._last_chunk_ts) * 1000.0,
                    trigger,
                    len(audio_s16) / 16000.0,
                ),
                flush=True,
            )
        self._active_task = asyncio.create_task(
            self._run_full_turn(audio_s16, my_epoch, t_turn_end, trigger, spec_task)
        )

    async def _run_full_turn(
        self,
        audio_s16: np.ndarray,
        epoch: int,
        t_turn_end: float,
        trigger: str,
        spec_task: Optional["asyncio.Task[Optional[Dict[str, Any]]]"] = None,
    ) -> None:
        try:
            await self._set_state("thinking", trigger=trigger)
            asr_data = None
            if spec_task is not None:
                try:
                    asr_data = await spec_task
                except asyncio.CancelledError:
                    asr_data = None
                except Exception:
                    asr_data = None
            asr_wait_ms = (time.perf_counter() - t_turn_end) * 1000.0
            print(
                "[gw] asr spec=%s wait=%.1fms used=%s"
                % (spec_task is not None, asr_wait_ms, asr_data is not None),
                flush=True,
            )
            if asr_data is None:
                b64_pcm = base64.b64encode(audio_s16.tobytes()).decode("ascii")
                resp = await self._client.post(
                    f"{self.asr_url}/transcribe",
                    json={"pcm_s16le_b64": b64_pcm, "sample_rate": 16000},
                )
                resp.raise_for_status()
                asr_data = resp.json()
            if epoch != self.epoch:
                return

            user_text = (asr_data.get("text") or "").strip()
            asr_ms = float(asr_data.get("asr_ms", 0.0))
            print(
                "[gw] llm_start at=%.1fms"
                % ((time.perf_counter() - t_turn_end) * 1000.0,),
                flush=True,
            )
            await self.send_json(
                {
                    "type": "asr_final",
                    "epoch": epoch,
                    "text": user_text,
                    "asr_ms": asr_ms,
                    "trigger": trigger,
                }
            )
            if not user_text:
                await self._set_state("idle")
                return

            await self._run_llm_and_tts(user_text, epoch, t_turn_end, asr_ms, asr_wait_ms)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await self.send_json({"type": "error", "epoch": epoch, "message": str(exc)})
            await self._set_state("idle")

    async def _run_text_turn_guarded(self, text: str, epoch: int, t_turn_end: float) -> None:
        try:
            await self._run_llm_and_tts(text, epoch, t_turn_end=t_turn_end, asr_ms=0.0)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await self.send_json({"type": "error", "epoch": epoch, "message": str(exc)})
            try:
                await self._set_state("idle")
            except Exception:
                pass

    async def _tts_stream_clause(self, clause: str, epoch: int, clause_idx: int):
        """Yield PCM chunks for one clause as the TTS thread produces them.

        The synthesis server is a blocking single-threaded socket server (the
        ApxInf SpeechRunner must stay on its creating thread), so the socket
        work runs in a worker thread and hands chunks back to the event loop.
        Closing the generator (barge-in / epoch change) shuts the socket down
        so the worker stops immediately and the TTS server sees the broken
        pipe instead of synthesizing the rest of an abandoned clause.
        """
        loop = asyncio.get_running_loop()
        q: "asyncio.Queue[Any]" = asyncio.Queue()
        host, port = self._tts_stream_host, self._tts_stream_port
        state = {"sock": None, "cancelled": False}

        def _push(item: Any) -> None:
            if state["cancelled"]:
                return
            try:
                loop.call_soon_threadsafe(q.put_nowait, item)
            except RuntimeError:
                # Event loop already closed during shutdown.
                pass

        def _worker() -> None:
            sock = None
            try:
                sock = socket.create_connection((host, port), timeout=30.0)
                state["sock"] = sock
                if state["cancelled"]:
                    return
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                # Read timeout: the server's own budget caps one clause well
                # below this, and a stalled worker must not pin a thread.
                sock.settimeout(60.0)
                req = json.dumps({"text": clause}, ensure_ascii=False) + "\n"
                sock.sendall(req.encode("utf-8"))
                while not state["cancelled"]:
                    head = _recv_exact(sock, 4)
                    if head is None:
                        break
                    n = struct.unpack("<I", head)[0]
                    if n == 0:
                        break
                    body = _recv_exact(sock, n)
                    if body is None:
                        break
                    _push(body)
            except Exception as exc:  # noqa: BLE001 - surfaced to the caller
                _push(exc)
            finally:
                if sock is not None:
                    try:
                        sock.close()
                    except Exception:
                        pass
                _push(None)

        fut = loop.run_in_executor(None, _worker)
        try:
            while True:
                item = await q.get()
                if item is None:
                    break
                if isinstance(item, Exception):
                    raise item
                yield item
        finally:
            state["cancelled"] = True
            sock = state.get("sock")
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    sock.close()
                except OSError:
                    pass
            try:
                await fut
            except Exception:
                pass

    def _trim_history(self, budget_chars: int = 1500) -> None:
        """Bound the conversation window by both message count and characters.

        The LLM KV cache holds 4096 positions; 1500 CJK-ish characters (~<=2
        tokens each in the worst case) plus the system prompt and 256 new
        tokens stays safely below that even for ten long turns.
        """
        if len(self.history) > 21:
            self.history = [self.history[0]] + self.history[-20:]
        if not self.history:
            return
        system_msg = self.history[0]
        rest = self.history[1:]
        total = sum(len(m.get("content") or "") for m in rest)
        while len(rest) > 1 and total > budget_chars:
            dropped = rest.pop(0)
            total -= len(dropped.get("content") or "")
        self.history = [system_msg] + rest

    async def _run_llm_and_tts(
        self,
        user_text: str,
        epoch: int,
        t_turn_end: float,
        asr_ms: float,
        asr_wait_ms: float = 0.0,
    ) -> None:
        self.history.append({"role": "user", "content": user_text})
        # Keep conversation window bounded by message count and by total
        # characters so the LLM prompt always fits the 4096-position KV cache.
        self._trim_history()

        clause_q: asyncio.Queue[Optional[str]] = asyncio.Queue()
        splitter = AdaptiveClauseSplitter(
            first_min_chars=int(os.environ.get("CLAUSE_FIRST_MIN_CHARS", "2")),
            first_max_chars=int(os.environ.get("CLAUSE_FIRST_MAX_CHARS", "6")),
            next_min_chars=int(os.environ.get("CLAUSE_NEXT_MIN_CHARS", "18")),
            next_max_chars=int(os.environ.get("CLAUSE_NEXT_MAX_CHARS", "48")),
            punct_only=os.environ.get("CLAUSE_PUNCT_ONLY", "0") == "1",
            hard_extra=int(os.environ.get("CLAUSE_HARD_EXTRA", "8")),
            avoid_dangling=os.environ.get("CLAUSE_AVOID_DANGLING", "1") == "1",
        )
        assistant_chunks: List[str] = []
        metrics: Dict[str, Any] = {
            "epoch": epoch,
            "asr_ms": round(asr_ms, 2),
            "asr_wait_ms": round(asr_wait_ms, 2),
            "llm_ttft_ms": None,
            "tts_first_ms": None,
            "ttfa_ms": None,
            "clauses": 0,
        }

        async def tts_consumer() -> None:
            clause_idx = 0
            while True:
                clause = await clause_q.get()
                if clause is None or epoch != self.epoch:
                    break
                if clause_idx == 0:
                    # Real measured boundary: LLM start -> first speakable clause.
                    metrics["first_clause_ready_ms"] = round(
                        (time.perf_counter() - t_turn_end) * 1000.0, 2
                    )
                    await self._set_state("speaking")
                t_tts0 = time.perf_counter()
                held = self._pause_llm()
                try:
                    if self.tts_stream_addr:
                        sr = self.tts_stream_sr
                        audio_bytes = b""
                        first_ms = None
                        pcm_gen = self._tts_stream_clause(clause, epoch, clause_idx)
                        try:
                            async for pcm in pcm_gen:
                                if epoch != self.epoch:
                                    break
                                if first_ms is None:
                                    first_ms = (time.perf_counter() - t_tts0) * 1000.0
                                    if held:
                                        self._resume_llm()
                                        held = False
                                    if clause_idx == 0:
                                        metrics["tts_first_ms"] = round(first_ms, 2)
                                        metrics["ttfa_ms"] = round(
                                            (time.perf_counter() - t_turn_end) * 1000.0, 2
                                        )
                                        print(
                                            "[gw] ttfa=%.1f | asr_wait=%.1f asr_ms=%.1f "
                                            "llm_ttft=%.1f first_clause_ready=%.1f "
                                            "tts_first=%.1f | clause=%r"
                                            % (
                                                metrics["ttfa_ms"],
                                                metrics.get("asr_wait_ms") or 0.0,
                                                asr_ms,
                                                metrics["llm_ttft_ms"] or 0.0,
                                                metrics["first_clause_ready_ms"],
                                                first_ms,
                                                clause[:16],
                                            ),
                                            flush=True,
                                        )
                                        await self.send_json({"type": "metrics", **metrics})
                                audio_bytes += pcm
                                await self.send_audio(pcm, sr, epoch, clause_idx)
                        finally:
                            # `async for` does not close an async generator on
                            # break/cancel; close explicitly so the worker socket
                            # is shut down immediately on barge-in.
                            await pcm_gen.aclose()
                        tts_ms = (time.perf_counter() - t_tts0) * 1000.0
                        if first_ms is None:
                            raise RuntimeError("tts stream produced no audio")
                    else:
                        tts_resp = await self._client.post(
                            f"{self.tts_url}/synthesize",
                            json={"text": clause, "text_lang": "zh", "format": "pcm"},
                        )
                        tts_resp.raise_for_status()
                        if epoch != self.epoch:
                            break
                        sr = int(tts_resp.headers.get("X-Sample-Rate", "48000"))
                        tts_ms = (time.perf_counter() - t_tts0) * 1000.0
                        if held:
                            self._resume_llm()
                            held = False
                        if clause_idx == 0:
                            metrics["tts_first_ms"] = round(tts_ms, 2)
                            metrics["ttfa_ms"] = round((time.perf_counter() - t_turn_end) * 1000.0, 2)
                            await self.send_json({"type": "metrics", **metrics})
                        audio_bytes = tts_resp.content
                        await self.send_audio(audio_bytes, sr, epoch, clause_idx)
                finally:
                    if held:
                        self._resume_llm()

                await self.send_json(
                    {
                        "type": "tts_clause",
                        "epoch": epoch,
                        "clause_idx": clause_idx,
                        "text": clause,
                        "tts_ms": round(tts_ms, 2),
                        "sample_rate": sr,
                        "audio_ms": round(len(audio_bytes) / 2.0 / sr * 1000.0, 1),
                    }
                )
                clause_idx += 1
                metrics["clauses"] = clause_idx

        tts_task = asyncio.create_task(tts_consumer())
        try:
            payload = {
                "messages": self.history,
                "max_tokens": 256,
                "temperature": 0.7,
                "top_k": 20,
                "top_p": 0.8,
                "repetition_penalty": 1.05,
                "enable_thinking": False,
                "stream": True,
            }
            async with self._client.stream(
                "POST", f"{self.llm_url}/v1/chat/completions", json=payload
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if epoch != self.epoch:
                        break
                    if not line.startswith("data: "):
                        continue
                    raw = line[6:].strip()
                    if raw == "[DONE]":
                        break
                    data = json.loads(raw)
                    if "error" in data:
                        raise RuntimeError(data["error"])
                    choices = data.get("choices") or []
                    if choices:
                        delta = (choices[0].get("delta") or {}).get("content") or ""
                        if delta:
                            if metrics["llm_ttft_ms"] is None and "ttft_ms" in data:
                                metrics["llm_ttft_ms"] = round(float(data["ttft_ms"]), 2)
                            assistant_chunks.append(delta)
                            await self.send_json(
                                {"type": "llm_delta", "epoch": epoch, "delta": delta}
                            )
                            for c in splitter.feed(delta):
                                await clause_q.put(c)
                    if "usage" in data:
                        metrics["llm_usage"] = data["usage"]

            rem = splitter.flush()
            if rem and epoch == self.epoch:
                await clause_q.put(rem)
            await clause_q.put(None)
            await tts_task

            full_reply = "".join(assistant_chunks).strip()
            if full_reply and epoch == self.epoch:
                self.history.append({"role": "assistant", "content": full_reply})
                self._trim_history()
                await self.send_json(
                    {"type": "llm_final", "epoch": epoch, "text": full_reply, "metrics": metrics}
                )
            if epoch == self.epoch:
                await self._set_state("idle")
        except asyncio.CancelledError:
            raise
        finally:
            # Always reap tts_consumer, including on LLM HTTP/SSE errors and
            # other exceptions; otherwise it stays blocked on clause_q.get()
            # forever and leaks one task per failed turn.
            if not tts_task.done():
                tts_task.cancel()
            try:
                await tts_task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
