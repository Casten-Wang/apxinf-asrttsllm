from __future__ import annotations

import asyncio
import base64
import copy
import hashlib
import json
import os
import re
import socket
import struct
import time
from typing import Any, Dict, List, Optional, Tuple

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


# --- Speculative-turn (P1) helpers -----------------------------------------
# Five explicit states.  S1/S2 live only while the speculative turn is a pure
# shadow (zero WS / zero self.* side effects); S3 hands the same LLM stream and
# TTS socket over to the real turn; S4 awaits child teardown before S0 is
# allowed again (the TTS worker accepts one request at a time).
SPEC_S0_LISTEN = "S0"
SPEC_S1_RUNNING = "S1"
SPEC_S2_READY = "S2"
SPEC_S3_ADOPTED = "S3"
SPEC_S4_DISCARDING = "S4"

_NORM_RE = re.compile(r"[\W_]+", re.UNICODE)

# Process-global TTS single-request gate: the TTS worker is serial across the
# whole process, not just one websocket session.
_GLOBAL_TTS_STATE: Dict[str, Any] = {"loop": None, "inflight": 0, "idle": None}


def _global_tts_state() -> Dict[str, Any]:
    loop = asyncio.get_running_loop()
    if _GLOBAL_TTS_STATE["loop"] is not loop:
        _GLOBAL_TTS_STATE["loop"] = loop
        _GLOBAL_TTS_STATE["inflight"] = 0
        ev = asyncio.Event()
        ev.set()
        _GLOBAL_TTS_STATE["idle"] = ev
    return _GLOBAL_TTS_STATE


def _norm_text(text: str) -> str:
    return _NORM_RE.sub("", text or "")


def _norm_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class SpecTurn:
    """Zero-side-effect speculative pre-run of the next assistant turn.

    The object is intentionally NOT registered in ``VoiceSession._active_task``
    (the finalize path cancels ``_active_task``); liveness is object identity
    (``session._spec_turn is spec``), not the session epoch.  Only the session
    task calls send_*; producers push into buffers (pre-adopt) or ``out_q``
    (post-adopt).
    """

    def __init__(
        self,
        seq: int,
        provisional_text: str,
        epoch: int,
        shadow_history: List[Dict[str, str]],
        splitter: Any,
        started_ts: float,
    ) -> None:
        norm = _norm_text(provisional_text)
        self.seq = seq
        self.epoch = epoch
        self.prov_text = provisional_text
        self.state = SPEC_S1_RUNNING
        self.live = False
        self.started_ts = started_ts
        self.adopted_ts: Optional[float] = None
        self.dropped_ts: Optional[float] = None
        self.reason: Optional[str] = None
        self.norm_hash = _norm_hash(norm)
        self.norm_len = len(norm)
        self.prov_chars = len(provisional_text)
        self.shadow_history = shadow_history
        self.splitter = splitter
        self.clause_q: asyncio.Queue[Optional[str]] = asyncio.Queue()
        self.out_q: asyncio.Queue[Tuple[Any, ...]] = asyncio.Queue()
        self.adopt_event = asyncio.Event()
        self.llm_task: Optional[asyncio.Task[Any]] = None
        self.tts_task: Optional[asyncio.Task[Any]] = None
        # Pre-adopt buffers (single event-loop thread: safe snapshots).
        self.deltas: List[str] = []
        # (pcm_bytes, clause_idx, sample_rate) tuples preserve TTS chunk edges.
        self.pcm_buf: List[Tuple[bytes, int, int]] = []
        self.pcm_bytes = 0
        self.overflow = False
        self.clause_dones: List[Tuple[Any, ...]] = []
        self.llm_done_pre = False
        self.full_reply = ""
        self.llm_ttft_ms: Optional[float] = None
        self.llm_usage: Any = None
        self.llm_error_pre: Optional[BaseException] = None
        self.tts_done_pre = False
        self.tts_error_pre: Optional[BaseException] = None
        self.assistant_chunks: List[str] = []
        # Timing helpers (relative to spec launch / turn_end at adopt).
        self.first_clause_ready_ts: Optional[float] = None
        self.tts_start0_ts: Optional[float] = None
        self.first_pcm_ts: Optional[float] = None
        self.tts_first_ms: Optional[float] = None
        self.clause0_text = ""


class VoiceSession:
    """Per-connection full-duplex voice pipeline orchestrator."""

    # S4 teardown: after cancellation, wait up to this long for children to
    # settle (socket shutdown / TTS inflight decrement) before returning.
    _SPEC_TEARDOWN_GRACE = 1.0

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
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=5.0))
        self._ws_lock = asyncio.Lock()

        # Opt-in system A/B/tracing switches (all default OFF: behavior unchanged).
        self._trace = os.environ.get("GW_TRACE", "0") == "1"
        self._asr_raw = os.environ.get("ASR_RAW_PCM", "0") == "1"
        self._dynamic_finalize = os.environ.get("VAD_DYNAMIC_FINALIZE", "0") == "1"
        self._dynamic_guard_frames = max(
            1, int(os.environ.get("VAD_DYNAMIC_GUARD_FRAMES", "8"))
        )
        # P2 opt-in text-aware endpointing (default OFF: VAD hangover only).
        # Provisional ASR text (launched at VAD_SPEC_ASR_FRAMES) is classified
        # into question/request/neutral/open; each class has its own silence
        # threshold so questions stay fast while statements/requests tolerate
        # internal pauses.  When ASR is not ready yet, finalization waits (up
        # to a bounded cap) instead of cutting at the fixed hangover.
        self._text_endpoint = os.environ.get("VAD_TEXT_ENDPOINT", "0") == "1"
        self._text_ep_question_frames = max(
            1, int(os.environ.get("VAD_TEXT_QUESTION_FRAMES", "12"))
        )
        self._text_ep_request_frames = max(
            1, int(os.environ.get("VAD_TEXT_REQUEST_FRAMES", "48"))
        )
        self._text_ep_neutral_frames = max(
            1, int(os.environ.get("VAD_TEXT_NEUTRAL_FRAMES", "48"))
        )
        self._text_ep_open_frames = max(
            1, int(os.environ.get("VAD_TEXT_OPEN_FRAMES", "80"))
        )
        self._text_ep_asr_timeout_frames = max(
            1, int(os.environ.get("VAD_TEXT_ASR_TIMEOUT_FRAMES", "90"))
        )
        self._text_ep_class: Optional[str] = None
        self._text_ep_target_frames: int = 0
        self._text_ep_text: str = ""
        self._text_ep_task: Optional[asyncio.Task[Any]] = None
        self._clause_before_delta = os.environ.get("GW_CLAUSE_BEFORE_DELTA", "0") == "1"
        self._llm_stop_only_first = os.environ.get("LLM_STOP_ONLY_FIRST", "0") == "1"
        # Hold the LLM paused for the WHOLE clause synthesis (serialize
        # LLM decode and TTS on the shared GPU) instead of resuming at the
        # first PCM chunk.  Default OFF keeps the legacy behavior.
        self._llm_stop_hold_clause = (
            os.environ.get("LLM_STOP_HOLD_CLAUSE", "0") == "1"
        )
        try:
            self._llm_stop_watchdog_s = max(
                0.5, float(os.environ.get("LLM_STOP_WATCHDOG_S", "2.0") or "2.0")
            )
        except Exception:
            self._llm_stop_watchdog_s = 2.0
        self._gw_llm_temperature = float(os.environ.get("GW_LLM_TEMPERATURE", "0.7"))
        self._gw_llm_top_k = int(os.environ.get("GW_LLM_TOP_K", "20"))
        self._gw_llm_top_p = float(os.environ.get("GW_LLM_TOP_P", "0.8"))
        self._gw_llm_repetition_penalty = float(
            os.environ.get("GW_LLM_REPETITION_PENALTY", "1.05")
        )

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
        if self._llm_stop_hold_clause and self.llm_stop_path:
            print("[gw] LLM_STOP_HOLD_CLAUSE=1", flush=True)
        self._llm_paused = False
        self._llm_paused_pid: Optional[int] = None
        self._llm_watchdog: Any = None
        self._last_chunk_ts: float = 0.0
        self._spec_task: Optional[asyncio.Task[Any]] = None
        self._endpoint_task: Optional[asyncio.Task[Any]] = None
        self._endpoint_complete: Optional[bool] = None
        self._endpoint_p: float = 0.0
        self._spec_asr_epoch: int = -1

        # --- P1 opt-in speculative turn (default OFF: VAD_SPEC_TURN=0) -------
        self._spec_turn_enabled = os.environ.get("VAD_SPEC_TURN", "0") == "1"
        self._spec_turn_min_silence = max(
            1, int(os.environ.get("VAD_SPEC_TURN_MIN_SILENCE", "8"))
        )
        self._spec_pcm_max_bytes = max(
            0, int(os.environ.get("SPEC_PCM_MAX_BYTES", "96000"))
        )
        self._spec_max_clauses = max(
            1, int(os.environ.get("SPEC_MAX_CLAUSES", "1"))
        )
        self._spec_turn: Optional[SpecTurn] = None
        self._spec_seq = 0
        self._tts_inflight = 0
        self._tts_idle = asyncio.Event()
        self._tts_idle.set()
        self._spec_turns_attempted = 0
        self._spec_turns_adopted = 0
        self._metrics_seq = 0
        # Optional P0a metrics JSONL sink (one line per completed turn).
        self._metrics_jsonl_path = os.environ.get("GW_METRICS_JSONL", "").strip()

    def _tts_inc(self) -> None:
        self._tts_inflight += 1
        self._tts_idle.clear()
        state = _global_tts_state()
        state["inflight"] += 1
        state["idle"].clear()

    def _tts_dec(self) -> None:
        self._tts_inflight = max(0, self._tts_inflight - 1)
        if self._tts_inflight == 0:
            self._tts_idle.set()
        state = _global_tts_state()
        state["inflight"] = max(0, int(state["inflight"]) - 1)
        if state["inflight"] == 0:
            state["idle"].set()

    async def _wait_tts_idle(self, timeout: float = 1.0) -> None:
        """Gate a new TTS request on the process-global serial TTS worker.

        Fail-closed: the worker accepts one request at a time, so on timeout
        we never open a second socket / fail open.  The caller's turn errors
        out cleanly instead of queueing behind a stuck request.
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            state = _global_tts_state()
            waits = []
            if self._tts_inflight > 0:
                waits.append(self._tts_idle.wait())
            if state["inflight"] > 0:
                waits.append(state["idle"].wait())
            if not waits:
                return
            remaining = deadline - loop.time()
            if remaining <= 0:
                print(
                    "[gw] tts_idle_timeout inflight=%d global=%d fail_closed=1"
                    % (self._tts_inflight, state["inflight"]),
                    flush=True,
                )
                raise RuntimeError("tts worker busy: timeout waiting for idle")
            try:
                await asyncio.wait_for(asyncio.gather(*waits), timeout=remaining)
            except asyncio.TimeoutError:
                print(
                    "[gw] tts_idle_timeout inflight=%d global=%d fail_closed=1"
                    % (self._tts_inflight, state["inflight"]),
                    flush=True,
                )
                raise RuntimeError("tts worker busy: timeout waiting for idle")

    def _next_metrics_seq(self) -> int:
        self._metrics_seq += 1
        return self._metrics_seq

    def _emit_metrics_jsonl(self, metrics: Dict[str, Any]) -> None:
        if not self._metrics_jsonl_path:
            return
        try:
            row = dict(metrics)
            row.setdefault("wall_ts", round(time.time(), 3))
            parent = os.path.dirname(self._metrics_jsonl_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(self._metrics_jsonl_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        except Exception:
            pass

    def _spec_adopt_rate(self) -> Optional[float]:
        if self._spec_turns_attempted <= 0:
            return None
        return round(
            self._spec_turns_adopted / float(self._spec_turns_attempted), 4
        )

    def _spec_alive(self, spec: SpecTurn) -> bool:
        return self._spec_turn is spec and spec.state in (
            SPEC_S1_RUNNING,
            SPEC_S2_READY,
            SPEC_S3_ADOPTED,
        )

    def _spec_metric_fields(
        self,
        spec: SpecTurn,
        adopt: bool,
        t_turn_end: float,
        waste_ms: Optional[float] = None,
    ) -> Dict[str, Any]:
        fields: Dict[str, Any] = {
            "spec_attempted": 1,
            "spec_adopt": 1 if adopt else 0,
            "spec_discard": 0 if adopt else 1,
            "spec_state": SPEC_S3_ADOPTED if adopt else SPEC_S4_DISCARDING,
            "spec_lead_ms": round((t_turn_end - spec.started_ts) * 1000.0, 2),
            "spec_waste_ms": 0.0 if adopt else round(waste_ms or 0.0, 2),
            "spec_launch_perf": round(spec.started_ts, 6),
            "spec_launch_ts": round(spec.started_ts, 6),
            "spec_adopt_perf": (
                round(spec.adopted_ts, 6) if (adopt and spec.adopted_ts) else None
            ),
            "spec_adopt_ts": (
                round(spec.adopted_ts, 6) if (adopt and spec.adopted_ts) else None
            ),
            "spec_adopt_rate": self._spec_adopt_rate(),
        }
        return fields

    def _make_clause_splitter(self) -> AdaptiveClauseSplitter:
        return AdaptiveClauseSplitter(
            first_min_chars=int(os.environ.get("CLAUSE_FIRST_MIN_CHARS", "3")),
            first_max_chars=int(os.environ.get("CLAUSE_FIRST_MAX_CHARS", "5")),
            next_min_chars=int(os.environ.get("CLAUSE_NEXT_MIN_CHARS", "18")),
            next_max_chars=int(os.environ.get("CLAUSE_NEXT_MAX_CHARS", "48")),
            punct_only=os.environ.get("CLAUSE_PUNCT_ONLY", "0") == "1",
            hard_extra=int(os.environ.get("CLAUSE_HARD_EXTRA", "8")),
            avoid_dangling=os.environ.get("CLAUSE_AVOID_DANGLING", "1") == "1",
        )

    @staticmethod
    def _trim_history_copy(hist: List[Dict[str, str]], budget_chars: int = 1500) -> List[Dict[str, str]]:
        """Pure version of _trim_history used by the shadow history."""
        if len(hist) > 21:
            hist = [hist[0]] + hist[-20:]
        if not hist:
            return hist
        system_msg = hist[0]
        rest = list(hist[1:])
        total = sum(len(m.get("content") or "") for m in rest)
        while len(rest) > 1 and total > budget_chars:
            dropped = rest.pop(0)
            total -= len(dropped.get("content") or "")
        return [system_msg] + rest

    async def close(self) -> None:
        await self._cancel_active(reason="close")
        # Never leave the LLM SIGSTOPped if the client disconnects while a
        # first-clause TTS request holds the pause.
        self._resume_llm()
        await self._drop_spec(reason="close")
        bg = list(self._bg_tasks)
        for task in bg:
            task.cancel()
        if bg:
            await self._await_tasks(bg, timeout=0.2)
        self._bg_tasks.clear()
        await self._client.aclose()

    def _trc(self, stage: str, **fields: Any) -> None:
        if not self._trace:
            return
        body = " ".join(f"{key}={value}" for key, value in fields.items())
        print(f"[gw-trace] {stage} {body}".rstrip(), flush=True)

    async def send_json(self, payload: Dict[str, Any]) -> None:
        async with self._ws_lock:
            try:
                await self.ws.send_text(json.dumps(payload, ensure_ascii=False))
            except Exception:
                pass

    def _send_json_bg(self, payload: Dict[str, Any]) -> None:
        """Send a non-critical JSON event without blocking the audio path."""
        task = asyncio.create_task(self.send_json(payload))
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    async def send_audio(self, pcm_bytes: bytes, sample_rate: int, epoch: int, clause_idx: int) -> None:
        async with self._ws_lock:
            try:
                # 8-byte header: [epoch: u32][sample_rate: u32] + s16le PCM
                header = struct.pack("<II", int(epoch), int(sample_rate))
                await self.ws.send_bytes(header + pcm_bytes)
            except Exception:
                pass

    def _set_state_nowait(self, new_state: str, **extra: Any) -> None:
        """Flip local state and queue the WS notification off the hot path."""
        self.state = new_state
        self._send_json_bg(
            {"type": "state", "state": new_state, "epoch": self.epoch, **extra}
        )

    async def _set_state(self, new_state: str, **extra: Any) -> None:
        self.state = new_state
        await self.send_json({"type": "state", "state": new_state, "epoch": self.epoch, **extra})

    async def _cancel_active(
        self, reason: str, keep_spec: Optional[SpecTurn] = None
    ) -> None:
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
        # An adopted turn owns the SpecTurn until completion; a cancelled
        # active task may leave it behind, so always reap it here unless the
        # finalize handoff explicitly keeps it alive.
        if self._spec_turn is not None and self._spec_turn is not keep_spec:
            await self._drop_spec_turn(
                self._spec_turn, reason=reason, timeout=0.2
            )
        if had_active:
            await self.send_json({"type": "barge_in", "epoch": self.epoch, "reason": reason})
        if had_active:
            self._resume_llm()

    async def handle_control(self, msg: Dict[str, Any]) -> None:
        mtype = msg.get("type")
        if mtype == "reset":
            self.epoch += 1
            await self._cancel_active("reset")
            await self._drop_spec(reason="reset")
            self.history = [{"role": "system", "content": self.system_prompt}]
            self._reset_vad_buffers()
            await self._set_state("idle")
        elif mtype == "barge_in":
            self.epoch += 1
            await self._cancel_active("client_barge_in")
            await self._drop_spec(reason="client_barge_in")
            await self._set_state("listening")
        elif mtype == "text_turn":
            # Direct text input (useful for CLI/web text fallback or debugging)
            text = (msg.get("text") or "").strip()
            if text:
                self.epoch += 1
                await self._cancel_active("new_text_turn")
                await self._drop_spec(reason="new_text_turn")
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
            if pid <= 1:
                return False
            os.kill(pid, signal.SIGSTOP)
            self._llm_paused = True
            self._llm_paused_pid = pid
            if self._trace:
                self._trc("llm_sigstop", pid=pid)
            # Watchdog: never leave the LLM stopped if the clause dies early.
            self._llm_watchdog = asyncio.get_running_loop().call_later(
                self._llm_stop_watchdog_s, self._resume_llm
            )
            return True
        except Exception:
            return False

    def _refresh_llm_watchdog(self) -> None:
        if not self._llm_paused:
            return
        try:
            if self._llm_watchdog is not None:
                self._llm_watchdog.cancel()
            self._llm_watchdog = asyncio.get_running_loop().call_later(
                self._llm_stop_watchdog_s, self._resume_llm
            )
        except Exception:
            pass

    async def _llm_watchdog_keepalive(self) -> None:
        interval = max(0.25, min(1.0, self._llm_stop_watchdog_s * 0.25))
        try:
            while True:
                await asyncio.sleep(interval)
                if not self._llm_paused:
                    return
                self._refresh_llm_watchdog()
        except asyncio.CancelledError:
            raise

    def _resume_llm(self) -> None:
        if self._llm_watchdog is not None:
            self._llm_watchdog.cancel()
            self._llm_watchdog = None
        if not self._llm_paused:
            return
        self._llm_paused = False
        pid = self._llm_paused_pid
        self._llm_paused_pid = None
        if pid is None or pid <= 1:
            return
        try:
            os.kill(pid, signal.SIGCONT)
            if self._trace:
                self._trc("llm_sigcont", pid=pid)
        except Exception:
            pass

    @staticmethod
    def _reap_task_exc(task: "asyncio.Task[Any]") -> None:
        try:
            task.exception()
        except BaseException:
            pass

    @staticmethod
    async def _await_tasks(
        tasks: List[Optional["asyncio.Task[Any]"]],
        timeout: float,
        grace: float = 1.0,
        cancel: bool = True,
    ) -> List["asyncio.Task[Any]"]:
        """Cancel (optionally) and await child settlement.

        Cancels once at entry, then waits up to max(timeout, grace) for the
        children's ``finally`` cleanup (socket close, inflight decrement).
        Never cancels a second time after grace (a second cancellation can
        abort the cleanup itself).  Returns the still-pending tasks so the
        caller does not regard S4 teardown as complete while any child lives.
        """
        live = [t for t in tasks if t is not None]
        if not live:
            return []
        try:
            if cancel:
                for t in live:
                    if not t.done():
                        t.cancel()
            budget = grace if grace > timeout else timeout
            done, pending = await asyncio.wait(live, timeout=budget)
        except asyncio.CancelledError:
            for t in live:
                if not t.done():
                    t.cancel()
            raise
        for t in done:
            VoiceSession._reap_task_exc(t)
        pending_list = list(pending)
        for t in pending_list:
            t.add_done_callback(VoiceSession._reap_task_exc)
        return pending_list

    def _cancel_endpoint_spec(self) -> None:
        if self._endpoint_task is not None:
            self._endpoint_task.cancel()
        self._endpoint_task = None
        self._endpoint_complete = None
        self._endpoint_p = 0.0

    @staticmethod
    def _release_spec_buffers(spec: SpecTurn) -> None:
        """Drop buffered payloads so discarded work is not retained."""
        spec.deltas.clear()
        spec.pcm_buf.clear()
        spec.clause_dones.clear()
        spec.shadow_history = []
        try:
            while True:
                spec.clause_q.get_nowait()
        except asyncio.QueueEmpty:
            pass
        try:
            while True:
                spec.out_q.get_nowait()
        except asyncio.QueueEmpty:
            pass

    def _on_spec_task_done(
        self, spec: SpecTurn, task: Optional["asyncio.Task[Any]"]
    ) -> None:
        """Pending S4 child finally settled: safe to release the SpecTurn."""
        if task is not None:
            self._reap_task_exc(task)
        if self._spec_turn is not spec:
            return
        for child in (spec.llm_task, spec.tts_task):
            if child is not None and not child.done():
                return
        self._release_spec_buffers(spec)
        if self._spec_turn is spec:
            self._spec_turn = None

    def _track_spec_pending(self, spec: SpecTurn, pending: List["asyncio.Task[Any]"] ) -> None:
        for t in pending:
            t.add_done_callback(
                lambda _t, s=spec: self._on_spec_task_done(s, _t)
            )

    async def _drop_spec_turn(
        self, spec: Optional[SpecTurn], reason: str = "drop", timeout: float = 0.2
    ) -> None:
        """S4: cancel + await SpecTurn children, close TTS socket, free buffers.

        If children are still pending after the teardown grace, do NOT clear
        ``_spec_turn`` (S0 stays closed) and keep a done-callback watching them
        until they settle.  Teardown is never declared complete while a child
        lives.
        """
        if spec is None:
            return
        already = spec.state == SPEC_S4_DISCARDING
        was_adopted = spec.state == SPEC_S3_ADOPTED or spec.live
        if not already:
            spec.state = SPEC_S4_DISCARDING
            spec.reason = reason
            spec.dropped_ts = time.perf_counter()
        spec.adopt_event.set()
        tasks: List[Optional["asyncio.Task[Any]"]] = [
            spec.llm_task,
            spec.tts_task,
        ]
        pending = await self._await_tasks(
            tasks,
            timeout=timeout,
            grace=self._SPEC_TEARDOWN_GRACE,
            cancel=not already,
        )
        self._release_spec_buffers(spec)
        if was_adopted:
            # Belt-and-suspenders: if an active adopted turn is waiting on
            # out_q, wake it so it can terminate instead of hanging.
            try:
                spec.out_q.put_nowait(("discard", reason))
            except Exception:
                pass
        if pending:
            # Keep _spec_turn registered (state S4) to block any new launch
            # until late children actually settle; reap their exceptions.
            self._track_spec_pending(spec, pending)
            for t in pending:
                t.add_done_callback(self._reap_task_exc)
            self._resume_llm()
            return
        if self._spec_turn is spec:
            self._spec_turn = None
        # Spec paths never call _pause_llm, but make the invariant explicit.
        self._resume_llm()

    async def _drop_spec(
        self,
        timeout: float = 0.2,
        reason: str = "drop",
        keep_turn: Optional[SpecTurn] = None,
    ) -> None:
        """Cancel provisional ASR/endpoint work and (optionally) SpecTurn."""
        asr_task, self._spec_task = self._spec_task, None
        self._cancel_endpoint_spec()
        if asr_task is not None:
            await self._await_tasks(
                [asr_task], timeout=timeout, grace=self._SPEC_TEARDOWN_GRACE
            )
        spec = self._spec_turn
        if spec is not None and spec is not keep_turn:
            await self._drop_spec_turn(spec, reason=reason, timeout=timeout)

    async def _post_asr(self, audio_s16: np.ndarray) -> Dict[str, Any]:
        """Submit ASR audio; optional raw PCM body with legacy JSON fallback."""
        if self._asr_raw:
            try:
                t0 = time.perf_counter()
                resp = await self._client.post(
                    f"{self.asr_url}/transcribe_pcm",
                    params={"sample_rate": 16000, "format": "s16le"},
                    content=audio_s16.tobytes(),
                    headers={"Content-Type": "application/octet-stream"},
                )
                if resp.status_code == 200:
                    if self._trace:
                        self._trc(
                            "asr_raw",
                            wall_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                        )
                    return resp.json()
                if resp.status_code != 404:
                    resp.raise_for_status()
            except Exception as exc:
                if self._trace:
                    self._trc("asr_raw_fallback", error=type(exc).__name__)
        b64_pcm = base64.b64encode(audio_s16.tobytes()).decode("ascii")
        resp = await self._client.post(
            f"{self.asr_url}/transcribe",
            json={"pcm_s16le_b64": b64_pcm, "sample_rate": 16000},
        )
        resp.raise_for_status()
        return resp.json()

    async def _spec_asr(self, audio_s16: np.ndarray) -> Optional[Dict[str, Any]]:
        try:
            t0 = time.perf_counter()
            data = await self._post_asr(audio_s16)
            wall_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            data["spec_asr_wall_ms"] = wall_ms
            if self._trace:
                self._trc(
                    "spec_asr_done",
                    wall_ms=wall_ms,
                    chars=len(data.get("text") or ""),
                )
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

    def _reset_text_endpoint(self) -> None:
        self._text_ep_class = None
        self._text_ep_target_frames = 0
        self._text_ep_text = ""
        self._text_ep_task = None

    def _text_endpoint_decision(self, text: str) -> Tuple[str, int]:
        """Classify provisional ASR text into an endpointing tier.

        SenseVoice/Qwen3-ASR inserts sentence punctuation even at internal
        pauses (e.g. "这是电影最动人的一幕。" mid-sentence), so punctuation
        alone cannot distinguish a finished statement from a pause.  The tiers
        trade latency for pause tolerance:
          question -> fast (192 ms), request/neutral -> 768 ms, open -> 1280 ms
        """
        s = (text or "").strip()
        if not s:
            return "neutral", self._text_ep_neutral_frames
        if s.endswith(("？", "?", "！", "!")):
            return "question", self._text_ep_question_frames
        core = re.sub(r"[。\.!！?？…~～\s]+$", "", s)
        if not core:
            return "neutral", self._text_ep_neutral_frames
        if core[-1] in "吗呢嘛吧啊呀啦么":
            return "question", self._text_ep_question_frames
        # Explicit open punctuation at the tail (rare after ASR normalization).
        if s[-1] in "，,、；;：:…-—":
            return "open", self._text_ep_open_frames
        open_end_words = (
            "因为", "所以", "但是", "可是", "不过", "而且", "并且", "然后",
            "接着", "还有", "另外", "比如", "比如说", "例如", "就是", "如果",
            "要是", "假如", "虽然", "尽管", "或者", "以及", "由于", "除了",
            "包括", "和", "跟", "与", "把", "被", "让", "而",
        )
        if core.endswith(open_end_words):
            return "open", self._text_ep_open_frames
        open_start_words = (
            "因为", "由于", "虽然", "尽管", "如果", "要是", "假如", "只要",
            "只有", "无论", "不管", "除了", "比如", "例如", "首先", "第一",
            "另外", "此外", "然后", "接着", "但是", "可是", "不过", "而且",
            "并且", "所以", "因此", "包括",
        )
        if core.startswith(open_start_words):
            # A fronted subordinate clause without its main-clause cue is
            # still open; once the main clause marker appears it is a normal
            # complete sentence (e.g. "因为...，所以...").
            if not re.search(
                r"所以|因此|于是|那么|就|才|但是|可是|不过|而且|并且|然后|最后|结果|还是",
                core,
            ):
                return "open", self._text_ep_open_frames
        request_starts = (
            "请", "帮我", "麻烦", "给我", "能不能", "可以帮", "介绍一下",
            "告诉我", "查一下", "说说", "讲讲", "列举",
        )
        if core.startswith(request_starts):
            return "request", self._text_ep_request_frames
        return "neutral", self._text_ep_neutral_frames

    def _text_endpoint_poll(self) -> Tuple[Optional[str], int]:
        """Resolve the cached endpoint tier once provisional ASR is ready."""
        if self._text_ep_class is not None:
            return self._text_ep_class, self._text_ep_target_frames
        task = self._spec_task
        task_id = id(task) if task is not None else None
        if task is None:
            return None, 0
        if self._text_ep_task is not task_id:
            # A fresh provisional ASR task for this silence stretch.
            self._text_ep_task = task_id
        if not task.done():
            return None, 0
        text = ""
        try:
            if not task.cancelled() and task.exception() is None:
                res = task.result()
                if isinstance(res, dict):
                    text = (res.get("text") or "").strip()
        except Exception:
            text = ""
        cls, frames = self._text_endpoint_decision(text)
        self._text_ep_class = cls
        self._text_ep_target_frames = frames
        self._text_ep_text = text
        if self._trace:
            self._trc(
                "text_endpoint_ready",
                cls=cls,
                frames=frames,
                silence_frames=self._silence_frames,
                chars=len(text),
            )
        return cls, frames

    def _launch_spec(self) -> None:
        if not self._speech_buf:
            return
        audio_s16 = np.concatenate(self._speech_buf)
        if len(audio_s16) < 3200:
            return
        if self._spec_task is None:
            if self._trace:
                self._trc(
                    "spec_launch",
                    samples=len(audio_s16),
                    silence_frames=self._silence_frames,
                )
            self._reset_text_endpoint()
            self._spec_task = asyncio.create_task(self._spec_asr(audio_s16))
            self._spec_asr_epoch = self.epoch
        if self.early_turn and self._endpoint_task is None:
            self._endpoint_task = asyncio.create_task(
                self._predict_endpoint(audio_s16.astype(np.float32) / 32768.0)
            )

    def _maybe_start_spec_turn(self) -> None:
        """S0 -> S1: single launch point, driven strictly by silence frames."""
        if not self._spec_turn_enabled:
            return
        if self._spec_turn is not None:
            return
        if self._active_task is not None and not self._active_task.done():
            return
        if self.state not in ("idle", "listening"):
            return
        if self._tts_inflight != 0 or _global_tts_state()["inflight"] != 0:
            return
        if self._silence_frames < self._spec_turn_min_silence:
            return
        if self._spec_asr_epoch != self.epoch:
            return
        task = self._spec_task
        if task is None or not task.done() or task.cancelled():
            return
        try:
            if task.exception() is not None:
                return
            asr_data = task.result()
        except Exception:
            return
        if not isinstance(asr_data, dict):
            return
        provisional_text = (asr_data.get("text") or "").strip()
        norm = _norm_text(provisional_text)
        if not provisional_text or not norm or len(norm) < 2:
            return
        # Invariants for S0 -> S1 (no active task, one SpecTurn, TTS idle).
        assert self._spec_turn is None
        assert self._tts_inflight == 0
        now = time.perf_counter()
        shadow = copy.deepcopy(self.history)
        shadow.append({"role": "user", "content": provisional_text})
        shadow = self._trim_history_copy(shadow)
        self._spec_seq += 1
        spec = SpecTurn(
            self._spec_seq,
            provisional_text,
            self.epoch,
            shadow,
            self._make_clause_splitter(),
            now,
        )
        self._spec_turn = spec
        self._spec_turns_attempted += 1
        spec.llm_task = asyncio.create_task(self._spec_llm_loop(spec))
        spec.tts_task = asyncio.create_task(self._spec_tts_loop(spec))
        for child in (spec.llm_task, spec.tts_task):
            self._bg_tasks.add(child)
            child.add_done_callback(self._bg_tasks.discard)
        if self._trace:
            self._trc(
                "spec_turn_start",
                seq=spec.seq,
                chars=len(provisional_text),
                norm_len=spec.norm_len,
                silence_frames=self._silence_frames,
                tts_inflight=self._tts_inflight,
            )

    async def _spec_llm_loop(self, spec: SpecTurn) -> None:
        """Shadow LLM stream: same payload/shadow history, zero WS sends."""
        payload = {
            "messages": spec.shadow_history,
            "max_tokens": 256,
            "temperature": self._gw_llm_temperature,
            "top_k": self._gw_llm_top_k,
            "top_p": self._gw_llm_top_p,
            "repetition_penalty": self._gw_llm_repetition_penalty,
            "enable_thinking": False,
            "stream": True,
        }
        try:
            async with self._client.stream(
                "POST", f"{self.llm_url}/v1/chat/completions", json=payload
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not self._spec_alive(spec):
                        return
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
                            if spec.llm_ttft_ms is None and "ttft_ms" in data:
                                spec.llm_ttft_ms = round(float(data["ttft_ms"]), 2)
                            spec.assistant_chunks.append(delta)
                            new_clauses = spec.splitter.feed(delta)
                            if self._clause_before_delta:
                                for clause in new_clauses:
                                    spec.clause_q.put_nowait(clause)
                                if spec.live:
                                    await spec.out_q.put(("delta", delta))
                                else:
                                    spec.deltas.append(delta)
                            else:
                                if spec.live:
                                    await spec.out_q.put(("delta", delta))
                                else:
                                    spec.deltas.append(delta)
                                for clause in new_clauses:
                                    spec.clause_q.put_nowait(clause)
                    if "usage" in data:
                        spec.llm_usage = data["usage"]
            if not self._spec_alive(spec):
                return
            rem = spec.splitter.flush()
            if rem:
                spec.clause_q.put_nowait(rem)
            spec.clause_q.put_nowait(None)
            full_reply = "".join(spec.assistant_chunks).strip()
            info = {"llm_ttft_ms": spec.llm_ttft_ms, "usage": spec.llm_usage}
            if spec.live:
                await spec.out_q.put(("llm_done", full_reply, info))
            else:
                spec.full_reply = full_reply
                spec.llm_done_pre = True
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if not self._spec_alive(spec):
                return
            if spec.live:
                try:
                    await spec.out_q.put(("llm_error", exc))
                except Exception:
                    pass
            else:
                spec.llm_error_pre = exc
                try:
                    spec.clause_q.put_nowait(None)
                except Exception:
                    pass

    async def _spec_tts_loop(self, spec: SpecTurn) -> None:
        """Shadow TTS consumer: clause 0 pre-synthesized without emitting."""
        clause_idx = 0
        try:
            while True:
                clause = await spec.clause_q.get()
                if clause is None:
                    break
                if not self._spec_alive(spec):
                    return
                if not spec.live and clause_idx >= self._spec_max_clauses:
                    # Only SPEC_MAX_CLAUSES clauses are pre-synthesized; wait
                    # for adopt (or cancellation on discard) before continuing.
                    while not spec.live and self._spec_alive(spec):
                        await spec.adopt_event.wait()
                    if not self._spec_alive(spec):
                        return
                if not self._spec_alive(spec):
                    return
                if clause_idx == 0:
                    spec.first_clause_ready_ts = time.perf_counter()
                    spec.clause0_text = clause
                # Gate on the serial single-request TTS worker: never open a
                # new socket while a previous (e.g. slow-cancelled) request is
                # still in flight.
                await self._wait_tts_idle()
                if not self._spec_alive(spec):
                    return
                held = False
                keepalive_task: Optional[asyncio.Task[Any]] = None
                if self._llm_stop_hold_clause and self.llm_stop_path:
                    held = self._pause_llm()
                    if held:
                        keepalive_task = asyncio.create_task(
                            self._llm_watchdog_keepalive()
                        )
                try:
                    t_tts0 = time.perf_counter()
                    if clause_idx == 0:
                        spec.tts_start0_ts = t_tts0
                    sr = self.tts_stream_sr
                    first_ms: Optional[float] = None
                    audio_parts: List[bytes] = []
                    if self.tts_stream_addr:
                        sr = self.tts_stream_sr
                        pcm_gen = self._tts_stream_clause(clause, spec.epoch, clause_idx)
                        try:
                            async for pcm in pcm_gen:
                                if not self._spec_alive(spec):
                                    return
                                is_first = first_ms is None
                                if is_first:
                                    now_pcm = time.perf_counter()
                                    first_ms = (now_pcm - t_tts0) * 1000.0
                                    spec.first_pcm_ts = now_pcm
                                    if clause_idx == 0:
                                        spec.tts_first_ms = round(first_ms, 2)
                                audio_parts.append(pcm)
                                if spec.live:
                                    await spec.out_q.put(("pcm", pcm, clause_idx, sr))
                                elif not spec.overflow:
                                    if (
                                        self._spec_pcm_max_bytes > 0
                                        and spec.pcm_bytes + len(pcm)
                                        <= self._spec_pcm_max_bytes
                                    ):
                                        spec.pcm_buf.append((pcm, clause_idx, sr))
                                        spec.pcm_bytes += len(pcm)
                                        if spec.state == SPEC_S1_RUNNING:
                                            spec.state = SPEC_S2_READY
                                    else:
                                        # Cap exceeded: keep draining the socket so
                                        # the single-request worker is never blocked;
                                        # overflow makes the spec non-adoptable so
                                        # adopted audio remains byte-exact.
                                        spec.overflow = True
                        finally:
                            await pcm_gen.aclose()
                        if first_ms is None:
                            raise RuntimeError("tts stream produced no audio")
                        tts_ms = (time.perf_counter() - t_tts0) * 1000.0
                        audio_bytes = b"".join(audio_parts)
                    else:
                        self._tts_inc()
                        try:
                            tts_resp = await self._client.post(
                                f"{self.tts_url}/synthesize",
                                json={"text": self._tts_clause_text(clause), "text_lang": "zh", "format": "pcm"},
                            )
                            tts_resp.raise_for_status()
                            if not self._spec_alive(spec):
                                return
                            sr = int(tts_resp.headers.get("X-Sample-Rate", "48000"))
                            tts_ms = (time.perf_counter() - t_tts0) * 1000.0
                            first_ms = tts_ms
                            spec.first_pcm_ts = time.perf_counter()
                            if clause_idx == 0:
                                spec.tts_first_ms = round(tts_ms, 2)
                            audio_bytes = tts_resp.content
                            audio_parts = [audio_bytes]
                            if audio_bytes:
                                if spec.live:
                                    await spec.out_q.put(("pcm", audio_bytes, clause_idx, sr))
                                elif not spec.overflow:
                                    if (
                                        self._spec_pcm_max_bytes > 0
                                        and spec.pcm_bytes + len(audio_bytes)
                                        <= self._spec_pcm_max_bytes
                                    ):
                                        spec.pcm_buf.append((audio_bytes, clause_idx, sr))
                                        spec.pcm_bytes += len(audio_bytes)
                                        if spec.state == SPEC_S1_RUNNING:
                                            spec.state = SPEC_S2_READY
                                    else:
                                        spec.overflow = True
                        finally:
                            self._tts_dec()
                    done_ev = (
                        "clause_done",
                        clause_idx,
                        clause,
                        round(tts_ms, 2),
                        sr,
                        round(len(audio_bytes) / 2.0 / sr * 1000.0, 1),
                        round(first_ms, 2),
                    )
                    if spec.live:
                        await spec.out_q.put(done_ev)
                    else:
                        spec.clause_dones.append(done_ev)
                finally:
                    if keepalive_task is not None:
                        keepalive_task.cancel()
                        try:
                            await keepalive_task
                        except asyncio.CancelledError:
                            pass
                    if held:
                        self._resume_llm()
                clause_idx += 1
            if not self._spec_alive(spec):
                return
            if spec.live:
                await spec.out_q.put(("tts_done",))
            else:
                spec.tts_done_pre = True
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if not self._spec_alive(spec):
                return
            if spec.live:
                try:
                    await spec.out_q.put(("tts_error", exc))
                except Exception:
                    pass
            else:
                spec.tts_error_pre = exc

    def _spec_adopt_ok(self, spec: SpecTurn, user_text: str, epoch: int) -> Tuple[bool, str]:
        """Adopt precondition: object identity + valid turn + norm-hash match."""
        if self._spec_turn is not spec:
            return False, "not_current"
        if spec.state not in (SPEC_S1_RUNNING, SPEC_S2_READY):
            return False, f"state_{spec.state}"
        if spec.llm_error_pre is not None or spec.tts_error_pre is not None:
            return False, "pre_error"
        if spec.overflow:
            return False, "pcm_overflow"
        if epoch != self.epoch:
            return False, "epoch_changed"
        for task in (spec.llm_task, spec.tts_task):
            if task is None:
                return False, "missing_task"
            if task.cancelled():
                return False, "task_cancelled"
            if task.done():
                try:
                    if task.exception() is not None:
                        return False, "task_exception"
                except asyncio.CancelledError:
                    return False, "task_cancelled"
        norm = _norm_text(user_text)
        if not norm or len(norm) < 2:
            return False, "norm_guard"
        if len(norm) != spec.norm_len or _norm_hash(norm) != spec.norm_hash:
            return False, "norm_mismatch"
        if user_text != spec.prov_text:
            return False, "text_mismatch"
        return True, "ok"

    async def _run_adopted_spec(
        self,
        spec: SpecTurn,
        user_text: str,
        epoch: int,
        t_turn_end: float,
        asr_ms: float,
        asr_wait_ms: float,
    ) -> None:
        """S3: continue the existing shadow LLM stream / TTS socket as the
        real turn, flushing buffered deltas and PCM chunks under the new epoch.
        """
        metrics: Dict[str, Any] = {
            "seq": self._next_metrics_seq(),
            "epoch": epoch,
            "asr_ms": round(asr_ms, 2),
            "asr_wait_ms": round(asr_wait_ms, 2),
            "llm_ttft_ms": spec.llm_ttft_ms,
            "tts_first_ms": None,
            "ttfa_ms": None,
            "clauses": 0,
        }
        if spec.llm_usage is not None:
            metrics["llm_usage"] = spec.llm_usage
        # Synchronous handoff: no await between state flip and buffer snapshot.
        spec.state = SPEC_S3_ADOPTED
        spec.adopted_ts = time.perf_counter()
        spec.live = True
        spec.adopt_event.set()
        buffered_deltas, spec.deltas = spec.deltas, []
        buffered_pcm, spec.pcm_buf = spec.pcm_buf, []
        buffered_dones, spec.clause_dones = spec.clause_dones, []
        llm_done = spec.llm_done_pre
        tts_done = spec.tts_done_pre
        full_reply = spec.full_reply if llm_done else ""
        self._spec_turns_adopted += 1
        metrics.update(self._spec_metric_fields(spec, True, t_turn_end))
        # Commit shadow history only now; assistant message is appended after
        # llm_done just like the baseline path.
        self.history = spec.shadow_history
        if self.history and self.history[-1].get("role") == "user":
            self.history[-1]["content"] = user_text
        speaking_sent = False
        if spec.first_clause_ready_ts is not None:
            self._set_state_nowait("speaking")
            speaking_sent = True

        async def emit_pcm(pcm: bytes, clause_idx: int, sr: int) -> None:
            nonlocal speaking_sent
            if not speaking_sent:
                self._set_state_nowait("speaking")
                speaking_sent = True
            first_pcm = clause_idx == 0 and metrics["ttfa_ms"] is None
            if first_pcm:
                now_pcm = time.perf_counter()
                if metrics["llm_ttft_ms"] is None and spec.llm_ttft_ms is not None:
                    metrics["llm_ttft_ms"] = spec.llm_ttft_ms
                tts_first = spec.tts_first_ms
                if tts_first is None:
                    base_ts = spec.tts_start0_ts or now_pcm
                    tts_first = round((now_pcm - base_ts) * 1000.0, 2)
                metrics["tts_first_ms"] = round(float(tts_first), 2)
                ready_ts = spec.first_clause_ready_ts or now_pcm
                raw_ready_ms = round((ready_ts - t_turn_end) * 1000.0, 2)
                metrics["first_clause_ready_ms"] = max(0.0, raw_ready_ms)
                metrics["spec_first_clause_ready_raw_ms"] = raw_ready_ms
                metrics["spec_first_clause_lead_ms"] = round(
                    max(0.0, (t_turn_end - ready_ts) * 1000.0), 2
                )
                metrics["ttfa_ms"] = round((now_pcm - t_turn_end) * 1000.0, 2)
            await self.send_audio(pcm, sr, epoch, clause_idx)
            if first_pcm:
                await self.send_json({"type": "metrics", **metrics})
                print(
                    "[gw] ttfa=%.1f | asr_wait=%.1f asr_ms=%.1f "
                    "llm_ttft=%.1f first_clause_ready=%.1f tts_first=%.1f | clause=%r"
                    " spec_adopt=1 spec_lead_ms=%.1f spec_waste_ms=0.0"
                    % (
                        metrics["ttfa_ms"],
                        metrics.get("asr_wait_ms") or 0.0,
                        asr_ms,
                        metrics["llm_ttft_ms"] or 0.0,
                        metrics.get("first_clause_ready_ms") or 0.0,
                        metrics["tts_first_ms"] or 0.0,
                        (spec.clause0_text or "")[:16],
                        metrics.get("spec_lead_ms") or 0.0,
                    ),
                    flush=True,
                )

        async def emit_clause_done(ev: Tuple[Any, ...]) -> None:
            _, clause_idx, clause, tts_ms, sr, audio_ms, _ = ev
            await self.send_json(
                {
                    "type": "tts_clause",
                    "epoch": epoch,
                    "clause_idx": clause_idx,
                    "text": clause,
                    "tts_ms": tts_ms,
                    "sample_rate": sr,
                    "audio_ms": audio_ms,
                }
            )
            metrics["clauses"] = clause_idx + 1

        try:
            for delta in buffered_deltas:
                if epoch != self.epoch:
                    return
                await self.send_json(
                    {"type": "llm_delta", "epoch": epoch, "delta": delta}
                )
            for pcm, clause_idx, sr in buffered_pcm:
                if epoch != self.epoch:
                    return
                await emit_pcm(pcm, clause_idx, sr)
            for ev in buffered_dones:
                if epoch != self.epoch:
                    return
                await emit_clause_done(ev)
            while not (llm_done and tts_done):
                if epoch != self.epoch or not self._spec_alive(spec):
                    return
                ev = await spec.out_q.get()
                if not self._spec_alive(spec):
                    return
                kind = ev[0]
                if kind == "discard":
                    return
                if kind == "delta":
                    await self.send_json(
                        {"type": "llm_delta", "epoch": epoch, "delta": ev[1]}
                    )
                elif kind == "pcm":
                    await emit_pcm(ev[1], ev[2], ev[3])
                elif kind == "clause_done":
                    await emit_clause_done(ev)
                elif kind == "llm_done":
                    llm_done = True
                    full_reply = ev[1] or ""
                    info = ev[2] if len(ev) > 2 else {}
                    if isinstance(info, dict):
                        if info.get("llm_ttft_ms") is not None:
                            metrics["llm_ttft_ms"] = info["llm_ttft_ms"]
                        if info.get("usage") is not None:
                            metrics["llm_usage"] = info["usage"]
                elif kind == "tts_done":
                    tts_done = True
                elif kind == "llm_error":
                    raise ev[1]
                elif kind == "tts_error":
                    raise ev[1]
            if full_reply and epoch == self.epoch:
                self.history.append({"role": "assistant", "content": full_reply})
                self._trim_history()
                await self.send_json(
                    {
                        "type": "llm_final",
                        "epoch": epoch,
                        "text": full_reply,
                        "metrics": metrics,
                    }
                )
            if epoch == self.epoch:
                await self._set_state("idle")
            self._emit_metrics_jsonl(metrics)
        finally:
            if self._spec_turn is spec:
                try:
                    pending = await self._await_tasks(
                        [spec.llm_task, spec.tts_task],
                        timeout=0.2,
                        grace=self._SPEC_TEARDOWN_GRACE,
                    )
                except asyncio.CancelledError:
                    pending = [
                        t
                        for t in (spec.llm_task, spec.tts_task)
                        if t is not None and not t.done()
                    ]
                if pending:
                    # Do not clear S4 tracking until children actually settle.
                    spec.state = SPEC_S4_DISCARDING
                    self._release_spec_buffers(spec)
                    self._track_spec_pending(spec, pending)
                    for t in pending:
                        t.add_done_callback(self._reap_task_exc)
                else:
                    self._release_spec_buffers(spec)
                    if self._spec_turn is spec:
                        self._spec_turn = None
                self._resume_llm()

    def _reset_vad_buffers(self) -> None:
        self._speech_buf.clear()
        self._in_speech = False
        self._speech_frames = 0
        self._silence_frames = 0
        self._reset_text_endpoint()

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
                await self._drop_spec(reason="speech_return")
                self._reset_text_endpoint()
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
                # A live SpecTurn was already dropped by the speech-return
                # branch above (or is discarded in _run_full_turn).  Do NOT
                # drop the provisional ASR task here: default-off must keep
                # the base behavior of reusing that transcript instead of a
                # duplicate full-buffer ASR request.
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
                    self._dynamic_finalize
                    and not self.early_turn
                    and self._spec_task is not None
                    and self._spec_task.done()
                    and self._silence_frames >= self._dynamic_guard_frames
                ):
                    if (
                        not self._spec_task.cancelled()
                        and self._spec_task.exception() is None
                        and self._spec_task.result() is not None
                    ):
                        await self._finalize_user_turn(
                            trigger=f"spec_ready(guard={self._silence_frames})"
                        )
                        return

                # Single launch point for P1 speculative LLM+TTS pre-run.
                # NOTE: when VAD_DYNAMIC_FINALIZE triggers above this line is
                # unreachable (variant C disabled/labeled; dynamic g8 gives
                # X~=0 headstart).
                self._maybe_start_spec_turn()

                if (
                    self.early_turn
                    and self._endpoint_complete
                    and self._endpoint_p >= self.early_turn_p
                ):
                    await self._finalize_user_turn(
                        trigger=f"smart_turn(p={self._endpoint_p:.2f})"
                    )
                    return

                if self._text_endpoint:
                    ep_cls, ep_frames = self._text_endpoint_poll()
                    if ep_cls is not None and self._silence_frames >= ep_frames:
                        await self._finalize_user_turn(
                            trigger=f"text_{ep_cls}(sil={self._silence_frames})"
                        )
                        return
                    if (
                        ep_cls is None
                        and self._spec_task is None
                        and self._silence_frames >= self.vad_hangover_frames
                    ):
                        # Too short for provisional ASR (<200 ms): close as a
                        # blip at the legacy hangover instead of waiting.
                        await self._finalize_user_turn(
                            trigger=f"text_no_asr(sil={self._silence_frames})"
                        )
                        return
                    if (
                        ep_cls is None
                        and self._silence_frames >= self._text_ep_asr_timeout_frames
                    ):
                        await self._finalize_user_turn(
                            trigger=f"text_asr_timeout(sil={self._silence_frames})"
                        )
                        return
                elif self._silence_frames >= self.vad_hangover_frames:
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
            await self._drop_spec(reason="empty_finalize")
            self._reset_vad_buffers()
            return
        audio_s16 = np.concatenate(self._speech_buf)
        silence_at_finalize = self._silence_frames
        # Detach the provisional ASR task; the SpecTurn (if any) is handed to
        # _run_full_turn for adopt/discard, so do not drop it here.
        spec_task, self._spec_task = self._spec_task, None
        self._cancel_endpoint_spec()
        self._reset_vad_buffers()

        # Ignore tiny blips < 200ms
        if len(audio_s16) < 3200:
            if spec_task is not None and not spec_task.done():
                spec_task.cancel()
            await self._await_tasks([spec_task], timeout=0.2)
            # Never tear down an active turn's live SpecTurn from a blip
            # (e.g. end_of_speech with pre-roll frames while adopted audio is
            # streaming): leave the active task/state untouched.
            if self._active_task is not None and not self._active_task.done():
                if self._trace:
                    self._trc("blip_ignored_active")
                return
            await self._drop_spec(reason="blip")
            await self._set_state("idle")
            return

        self.epoch += 1
        my_epoch = self.epoch
        spec_turn = self._spec_turn
        await self._cancel_active("new_turn", keep_spec=spec_turn)
        t_turn_end = time.perf_counter()
        if self._trace:
            self._trc(
                "turn_end",
                trigger=trigger,
                speech_s=round(len(audio_s16) / 16000.0, 3),
                silence_frames=silence_at_finalize,
                lag_ms=round((t_turn_end - self._last_chunk_ts) * 1000.0, 1)
                if self._last_chunk_ts
                else -1.0,
                spec_pending=spec_task is not None,
                spec_turn=spec_turn.seq if spec_turn is not None else None,
            )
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
            self._run_full_turn(
                audio_s16, my_epoch, t_turn_end, trigger, spec_task, spec_turn
            )
        )

    async def _run_full_turn(
        self,
        audio_s16: np.ndarray,
        epoch: int,
        t_turn_end: float,
        trigger: str,
        spec_task: Optional["asyncio.Task[Optional[Dict[str, Any]]]"] = None,
        spec_turn: Optional[SpecTurn] = None,
    ) -> None:
        adopted = False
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
                asr_data = await self._post_asr(audio_s16)
            if epoch != self.epoch:
                return

            user_text = (asr_data.get("text") or "").strip()
            asr_ms = float(asr_data.get("asr_ms", 0.0))
            if self._trace:
                self._trc(
                    "asr_ready",
                    asr_wait_ms=round(asr_wait_ms, 2),
                    asr_ms=round(asr_ms, 2),
                    used_spec=spec_task is not None,
                    spec_wall_ms=asr_data.get("spec_asr_wall_ms"),
                    chars=len(user_text),
                )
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

            adopt = False
            reason = "no_spec"
            if spec_turn is not None:
                adopt, reason = self._spec_adopt_ok(spec_turn, user_text, epoch)
            if adopt and spec_turn is not None:
                adopted = True
                if self._trace:
                    self._trc(
                        "spec_turn_adopt",
                        seq=spec_turn.seq,
                        lead_ms=round((t_turn_end - spec_turn.started_ts) * 1000.0, 2),
                    )
                await self._run_adopted_spec(
                    spec_turn, user_text, epoch, t_turn_end, asr_ms, asr_wait_ms
                )
                return

            spec_fields: Optional[Dict[str, Any]] = None
            if spec_turn is not None:
                if self._trace:
                    self._trc(
                        "spec_turn_discard", seq=spec_turn.seq, reason=reason
                    )
                waste_ms = (time.perf_counter() - spec_turn.started_ts) * 1000.0
                await self._drop_spec_turn(
                    spec_turn, reason=f"discard:{reason}", timeout=0.2
                )
                # Account teardown wait in the wasted-window metric.
                waste_ms = (time.perf_counter() - spec_turn.started_ts) * 1000.0
                spec_fields = self._spec_metric_fields(
                    spec_turn, False, t_turn_end, waste_ms=waste_ms
                )
            await self._run_llm_and_tts(
                user_text,
                epoch,
                t_turn_end,
                asr_ms,
                asr_wait_ms,
                spec_fields=spec_fields,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await self.send_json({"type": "error", "epoch": epoch, "message": str(exc)})
            await self._set_state("idle")
        finally:
            if spec_turn is not None and self._spec_turn is spec_turn:
                # Safety net for cancellation/errors before handoff completion.
                try:
                    await self._drop_spec_turn(
                        spec_turn,
                        reason="turn_finally",
                        timeout=0.2,
                    )
                except asyncio.CancelledError:
                    pass
            self._resume_llm()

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

    @staticmethod
    def _tts_sanitize_text(text: str) -> str:
        """Clean LLM markdown/newlines for TTS without touching UI text."""
        t = str(text)
        if not t:
            return t
        t = t.replace("\ufffd", "，")
        # Newlines between two speakable chars become a short comma pause;
        # leftover newlines next to punctuation/edges are dropped.
        t = re.sub(
            r"(?<=[^\s，,、；;：:。！？!?])[ \t]*[\r\n]+[ \t]*(?=[^\s，,、；;：:。！？!?])",
            "，",
            t,
        )
        t = re.sub(r"[\r\n]+", "", t)
        t = re.sub(r"[*_`#>]+", "", t)
        t = re.sub(r"^\s*(?:[-*•·]|\d+\s*[\.、)）])\s*", "", t)
        t = re.sub(r"[ \t]+", " ", t).strip()
        t = re.sub(r"^[，,、；;：:\s]+", "", t)
        return t

    def _tts_clause_base(self, clause: str) -> str:
        raw = str(clause)
        text = raw
        if os.environ.get("TTS_TEXT_SAFE", "0") == "1":
            text = self._tts_sanitize_text(raw) or raw.strip()
        if (
            os.environ.get("CLAUSE_CONT_PUNCT", "0") == "1"
            and getattr(clause, "needs_continuation", False)
        ):
            if text and text[-1] not in "，,、；;：:。！？!?.":
                return text + "，"
            if not text:
                return "，"
        return text

    @staticmethod
    def _tts_punct_clean(text: str) -> str:
        """Normalize clause-final punctuation for Qwen3-TTS (opt-in).

        Repeated or mixed terminal punctuation (e.g. ``。。``, ``？。``,
        ``！。``) and trailing soft separators are a major source of silent
        EOS misses on NX.  Collapse them to a single clean terminal mark and
        strip trailing soft separators so the terminal-safe step can append
        exactly one suffix when needed.
        """
        if not text:
            return text
        text = re.sub(r"[，,、；;：:\s]+$", "", text)
        text = re.sub(r"([。！？!?])(?:[。！？!?，,、；;：:]+)+$", r"\1", text)
        return text

    def _tts_terminal_safe(self, text: str) -> str:
        suffix = os.environ.get("TTS_TERMINAL_SUFFIX", "。")
        if not text:
            return text
        if os.environ.get("TTS_PUNCT_DEDUP", "0") == "1":
            cleaned = self._tts_punct_clean(text)
            if not cleaned:
                return text
            if cleaned[-1] in "。！？!?.":
                return cleaned
            return cleaned + suffix
        return text + suffix

    def _tts_clause_text(self, clause: str) -> str:
        """TTS-facing text for one clause (UI/subtitle text stays unchanged).

        CLAUSE_CONT_PUNCT=1 appends a comma to hard-cut continuation clauses
        so prosody does not fall at the cut. TTS_TEXT_SAFE=1 cleans markdown,
        list markers and newlines and appends one terminal full stop:
        Qwen3-TTS on NX deterministically misses EOS for some clauses (e.g. a
        lone trailing comma/period), streaming near-silence until the runaway
        guard; the extra stop makes EOS reliable.
        """
        text = self._tts_clause_base(clause)
        if os.environ.get("TTS_TEXT_SAFE", "0") == "1":
            text = self._tts_terminal_safe(text)
        return text

    def _tts_clause_candidates(self, clause: str) -> List[str]:
        primary = self._tts_clause_text(clause)
        if os.environ.get("TTS_RETRY_SILENT", "0") != "1":
            return [primary]
        base = self._tts_clause_base(clause)
        if os.environ.get("TTS_PUNCT_DEDUP", "0") == "1":
            cleaned = self._tts_punct_clean(base)
            core = cleaned.rstrip("。！？!?. ")
            if not core:
                extras = []
            elif base.endswith(("。", "！", "？", "!", "?", ".", "，", ",", "、", "；", ";", "：", ":")):
                extras = [core + "！", core + "。", core + "，。", core + "。，。"]
            else:
                extras = [cleaned + "。", cleaned + "！", cleaned + "，。", cleaned + "。，。"]
            out = [primary]
            for cand in extras:
                if cand and cand not in out:
                    out.append(cand)
            return out
        soft = "，,、；;：:"
        if base and base[-1] in soft:
            stripped = base.rstrip(soft)
            extras = [base + "！"]
            if stripped:
                extras.append(stripped + "。")
            extras += [base + "。，。", base + "。。"]
        elif base.endswith(("。", "！", "？", "!", "?", ".")):
            # "!" first: on NX the .。 variant most often loses EOS silently;
            # the exc-bang tail is the most reliable single retry across both
            # stream configs (probe7: 6/6 on the known failures).
            extras = [base + "！", base + "，。", base + "。，。", base + "。"]
        else:
            extras = [base + "。", base + "，。", base + "。，。", base + "！"]
        out = [primary]
        for cand in extras:
            if cand and cand not in out:
                out.append(cand)
        return out

    @staticmethod
    def _tts_first_active_offset(
        data: bytes, sr: int, threshold: float = 0.010, win_ms: float = 10.0
    ) -> Optional[int]:
        """Byte offset of the first 10 ms window whose RMS exceeds threshold."""
        win = max(1, int(sr * win_ms / 1000.0))
        n_win = (len(data) // 2) // win
        if n_win <= 0:
            return None
        arr = np.frombuffer(data[: n_win * win * 2], dtype=np.int16).astype(np.float32)
        arr = arr.reshape(n_win, win) * (1.0 / 32768.0)
        rms = np.sqrt(np.mean(arr * arr, axis=1))
        hits = np.where(rms > threshold)[0]
        if len(hits) == 0:
            return None
        return int(hits[0]) * win * 2

    async def _tts_stream_clause(self, clause: str, epoch: int, clause_idx: int):
        """Yield PCM chunks for one clause as the TTS thread produces them.

        Uses non-blocking sockets directly on the event loop instead of a
        worker thread + queue hop per chunk. Closing the generator (barge-in /
        epoch change) closes the socket so the TTS server stops synthesis.

        Env-gated guards (all default OFF = legacy behavior):
        - TTS_TRIM_LEAD=1: drop the TTS model's per-clause leading silence
          (observed 0-560 ms) keeping TTS_TRIM_PREROLL_MS before speech onset.
        - TTS_RETRY_SILENT=1: if no speech onset appears within
          TTS_RETRY_ABORT_MS (EOS missed -> near-silence), close the request
          early and retry the same clause with an alternate punctuation
          variant; UI/clause text is unchanged.  If speech starts and then
          turns into a long digital-silence tail (>= TTS_TAIL_ABORT_MS,
          default 600 ms; normal clauses end with <=120 ms), close early too;
          non-final candidates retry the next variant, the final candidate
          just drops the dead tail.
        """
        loop = asyncio.get_running_loop()
        t_gen = time.perf_counter()
        host, port = self._tts_stream_host, self._tts_stream_port
        sr = int(getattr(self, "tts_stream_sr", 24000) or 24000)
        retry_silent = os.environ.get("TTS_RETRY_SILENT", "0") == "1"
        trim_lead = os.environ.get("TTS_TRIM_LEAD", "0") == "1" or retry_silent
        threshold = float(os.environ.get("TTS_TRIM_THRESHOLD", "0.010"))
        preroll_bytes = int(float(os.environ.get("TTS_TRIM_PREROLL_MS", "30")) * sr / 1000.0) * 2
        max_lead_ms = float(os.environ.get("TTS_TRIM_LEAD_MAX_MS", "800"))
        abort_ms = float(os.environ.get("TTS_RETRY_ABORT_MS", "900"))
        tail_abort_ms = float(
            os.environ.get("TTS_TAIL_ABORT_MS", "600" if retry_silent else "0")
        )
        candidates = self._tts_clause_candidates(clause)
        inc = getattr(self, "_tts_inc", None)
        dec = getattr(self, "_tts_dec", None)
        counted = False
        if callable(inc):
            inc()
            counted = True
        try:
            for attempt, tts_text in enumerate(candidates):
                last_attempt = attempt == len(candidates) - 1
                sock = None
                emitted = False
                pending = bytearray()
                trimming = trim_lead
                try:
                    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    sock.setblocking(False)
                    try:
                        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    except OSError:
                        pass
                    await asyncio.wait_for(loop.sock_connect(sock, (host, port)), timeout=30.0)
                    req = (json.dumps({"text": tts_text}, ensure_ascii=False) + "\n").encode("utf-8")
                    await asyncio.wait_for(loop.sock_sendall(sock, req), timeout=30.0)
                    sent_ts = time.perf_counter()
                    if self._trace:
                        self._trc(
                            "tts_connected",
                            setup_ms=round((sent_ts - t_gen) * 1000.0, 2),
                            chars=len(tts_text),
                            attempt=attempt,
                        )
                    chunk_idx = 0
                    buf = bytearray()
                    tail_sil_ms = 0.0
                    tail_aborted = False
                    while True:
                        while len(buf) < 4:
                            chunk = await asyncio.wait_for(loop.sock_recv(sock, 65536), timeout=60.0)
                            if not chunk:
                                break
                            buf.extend(chunk)
                        if len(buf) < 4:
                            break
                        n = struct.unpack_from("<I", buf, 0)[0]
                        del buf[:4]
                        if n == 0:
                            break
                        while len(buf) < n:
                            chunk = await asyncio.wait_for(
                                loop.sock_recv(sock, max(65536, n - len(buf))), timeout=60.0
                            )
                            if not chunk:
                                break
                            buf.extend(chunk)
                        if len(buf) < n:
                            break
                        body = bytes(buf[:n])
                        del buf[:n]
                        chunk_idx += 1
                        if self._trace:
                            self._trc(
                                "tts_chunk",
                                idx=clause_idx,
                                n=chunk_idx,
                                bytes=len(body),
                                ms=round((time.perf_counter() - sent_ts) * 1000.0, 2),
                                attempt=attempt,
                            )
                        if not trimming:
                            if tail_abort_ms > 0.0:
                                active = (
                                    self._tts_first_active_offset(
                                        body, sr, threshold, win_ms=5.0
                                    )
                                    is not None
                                )
                                if active:
                                    tail_sil_ms = 0.0
                                else:
                                    tail_sil_ms += len(body) / 2.0 / sr * 1000.0
                                    if tail_sil_ms >= tail_abort_ms:
                                        tail_aborted = True
                                        break
                            emitted = True
                            yield body
                            continue
                        pending.extend(body)
                        active_off = self._tts_first_active_offset(pending, sr, threshold)
                        if active_off is not None:
                            start = max(0, active_off - preroll_bytes)
                            if start % 2:
                                start -= 1
                            out = bytes(pending[start:])
                            pending.clear()
                            trimming = False
                            if out:
                                emitted = True
                                yield out
                        else:
                            dur_ms = len(pending) / 2.0 / sr * 1000.0
                            if retry_silent and not last_attempt:
                                if dur_ms >= abort_ms:
                                    break
                            elif dur_ms >= max_lead_ms:
                                out = bytes(pending)
                                pending.clear()
                                trimming = False
                                if out:
                                    emitted = True
                                    yield out
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if self._trace:
                        self._trc("tts_attempt_error", attempt=attempt, error=repr(exc))
                finally:
                    if sock is not None:
                        try:
                            sock.shutdown(socket.SHUT_RDWR)
                        except OSError:
                            pass
                        try:
                            sock.close()
                        except OSError:
                            pass
                if emitted and not (tail_aborted and not last_attempt):
                    if tail_aborted:
                        print(
                            "[gw-tts] tail-cut clause=%d attempt=%d/%d text=%r"
                            % (clause_idx, attempt + 1, len(candidates), tts_text),
                            flush=True,
                        )
                    return
                if not last_attempt:
                    if tail_aborted:
                        print(
                            "[gw-tts] retry clause=%d attempt=%d/%d text=%r "
                            "(speech then >%d ms silence)"
                            % (
                                clause_idx,
                                attempt + 1,
                                len(candidates),
                                tts_text,
                                int(tail_abort_ms),
                            ),
                            flush=True,
                        )
                    else:
                        print(
                            "[gw-tts] retry clause=%d attempt=%d/%d text=%r (no speech onset)"
                            % (clause_idx, attempt + 1, len(candidates), tts_text),
                            flush=True,
                        )
                    continue
                if pending and not emitted:
                    yield bytes(pending)
                return
        finally:
            if counted and callable(dec):
                dec()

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
        spec_fields: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.history.append({"role": "user", "content": user_text})
        # Keep conversation window bounded by message count and by total
        # characters so the LLM prompt always fits the 4096-position KV cache.
        self._trim_history()

        clause_q: asyncio.Queue[Optional[str]] = asyncio.Queue()
        splitter = AdaptiveClauseSplitter(
            first_min_chars=int(os.environ.get("CLAUSE_FIRST_MIN_CHARS", "3")),
            first_max_chars=int(os.environ.get("CLAUSE_FIRST_MAX_CHARS", "5")),
            next_min_chars=int(os.environ.get("CLAUSE_NEXT_MIN_CHARS", "18")),
            next_max_chars=int(os.environ.get("CLAUSE_NEXT_MAX_CHARS", "48")),
            punct_only=os.environ.get("CLAUSE_PUNCT_ONLY", "0") == "1",
            hard_extra=int(os.environ.get("CLAUSE_HARD_EXTRA", "8")),
            avoid_dangling=os.environ.get("CLAUSE_AVOID_DANGLING", "1") == "1",
        )
        assistant_chunks: List[str] = []
        metrics: Dict[str, Any] = {
            "seq": self._next_metrics_seq(),
            "epoch": epoch,
            "asr_ms": round(asr_ms, 2),
            "asr_wait_ms": round(asr_wait_ms, 2),
            "llm_ttft_ms": None,
            "tts_first_ms": None,
            "ttfa_ms": None,
            "clauses": 0,
        }
        if spec_fields:
            metrics.update(spec_fields)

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
                    # Off the critical path: don't wait for the state WS frame
                    # before opening the TTS stream / sending the request.
                    self._set_state_nowait("speaking")
                if self._trace:
                    self._trc(
                        "tts_clause_start",
                        idx=clause_idx,
                        abs_ms=round((time.perf_counter() - t_turn_end) * 1000.0, 2),
                        chars=len(clause),
                    )
                # Wait for any stale in-flight TTS (e.g. slow-cancelled spec)
                # before opening a new single-request socket, and before
                # taking any LLM SIGSTOP hold.
                await self._wait_tts_idle()
                if epoch != self.epoch:
                    break
                t_tts0 = time.perf_counter()
                held = False
                if not self._llm_stop_only_first or clause_idx == 0:
                    held = self._pause_llm() or self._llm_paused
                elif self._llm_paused:
                    self._resume_llm()
                hold_whole = bool(held and self._llm_stop_hold_clause)
                keepalive_task: Optional[asyncio.Task[Any]] = None
                if hold_whole:
                    keepalive_task = asyncio.create_task(
                        self._llm_watchdog_keepalive()
                    )
                try:
                    if self.tts_stream_addr:
                        sr = self.tts_stream_sr
                        audio_parts: List[bytes] = []
                        first_ms = None
                        pcm_gen = self._tts_stream_clause(clause, epoch, clause_idx)
                        try:
                            async for pcm in pcm_gen:
                                if epoch != self.epoch:
                                    break
                                first_pcm = first_ms is None
                                if first_pcm:
                                    first_ms = (time.perf_counter() - t_tts0) * 1000.0
                                    if held and not hold_whole:
                                        self._resume_llm()
                                        held = False
                                    if clause_idx == 0:
                                        metrics["tts_first_ms"] = round(first_ms, 2)
                                        metrics["ttfa_ms"] = round(
                                            (time.perf_counter() - t_turn_end) * 1000.0, 2
                                        )
                                    if self._trace:
                                        self._trc(
                                            "tts_first_pcm",
                                            idx=clause_idx,
                                            first_ms=round(first_ms, 2),
                                            bytes=len(pcm),
                                            abs_ms=round(
                                                (time.perf_counter() - t_turn_end) * 1000.0, 2
                                            ),
                                        )
                                audio_parts.append(pcm)
                                if hold_whole and self._llm_paused:
                                    self._refresh_llm_watchdog()
                                # Audio first, metrics/log second: the client
                                # gets the first PCM without waiting for a JSON
                                # serialization/WS frame ahead of it.
                                await self.send_audio(pcm, sr, epoch, clause_idx)
                                if first_pcm and clause_idx == 0:
                                    await self.send_json({"type": "metrics", **metrics})
                                    spec_log = ""
                                    if spec_fields:
                                        spec_log = (
                                            " spec_adopt=%s spec_waste_ms=%.1f spec_lead_ms=%.1f"
                                            % (
                                                spec_fields.get("spec_adopt"),
                                                spec_fields.get("spec_waste_ms") or 0.0,
                                                spec_fields.get("spec_lead_ms") or 0.0,
                                            )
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
                                        )
                                        + spec_log,
                                        flush=True,
                                    )
                        finally:
                            # `async for` does not close an async generator on
                            # break/cancel; close explicitly so the worker socket
                            # is shut down immediately on barge-in.
                            await pcm_gen.aclose()
                        audio_bytes = b"".join(audio_parts)
                        tts_ms = (time.perf_counter() - t_tts0) * 1000.0
                        if self._trace:
                            self._trc(
                                "tts_clause_end",
                                idx=clause_idx,
                                wall_ms=round(tts_ms, 2),
                                bytes=len(audio_bytes),
                                audio_ms=round(len(audio_bytes) / 2.0 / sr * 1000.0, 1),
                                first_ms=round(first_ms, 2) if first_ms is not None else None,
                            )
                        if first_ms is None:
                            raise RuntimeError("tts stream produced no audio")
                    else:
                        self._tts_inc()
                        try:
                            tts_resp = await self._client.post(
                                f"{self.tts_url}/synthesize",
                                json={"text": self._tts_clause_text(clause), "text_lang": "zh", "format": "pcm"},
                            )
                            tts_resp.raise_for_status()
                            if epoch != self.epoch:
                                break
                            sr = int(tts_resp.headers.get("X-Sample-Rate", "48000"))
                            tts_ms = (time.perf_counter() - t_tts0) * 1000.0
                            if held and not hold_whole:
                                self._resume_llm()
                                held = False
                            if clause_idx == 0:
                                metrics["tts_first_ms"] = round(tts_ms, 2)
                                metrics["ttfa_ms"] = round((time.perf_counter() - t_turn_end) * 1000.0, 2)
                                await self.send_json({"type": "metrics", **metrics})
                            audio_bytes = tts_resp.content
                            await self.send_audio(audio_bytes, sr, epoch, clause_idx)
                        finally:
                            self._tts_dec()
                finally:
                    if keepalive_task is not None:
                        keepalive_task.cancel()
                        try:
                            await keepalive_task
                        except asyncio.CancelledError:
                            pass
                    if held:
                        keep_paused = bool(
                            hold_whole
                            and epoch == self.epoch
                            and not clause_q.empty()
                        )
                        if not keep_paused:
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
                "temperature": self._gw_llm_temperature,
                "top_k": self._gw_llm_top_k,
                "top_p": self._gw_llm_top_p,
                "repetition_penalty": self._gw_llm_repetition_penalty,
                "enable_thinking": False,
                "stream": True,
            }
            if self._trace:
                self._trc(
                    "llm_req",
                    abs_ms=round((time.perf_counter() - t_turn_end) * 1000.0, 2),
                    messages=len(self.history),
                    temperature=self._gw_llm_temperature,
                )
            llm_trace_idx = 0
            llm_prev_ts = time.perf_counter()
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
                            new_clauses = splitter.feed(delta)
                            now_d = time.perf_counter()
                            if self._trace:
                                llm_trace_idx += 1
                                self._trc(
                                    "llm_delta",
                                    i=llm_trace_idx,
                                    abs_ms=round((now_d - t_turn_end) * 1000.0, 1),
                                    gap_ms=round((now_d - llm_prev_ts) * 1000.0, 1),
                                    chars=len(delta),
                                    clauses=len(new_clauses),
                                )
                                llm_prev_ts = now_d
                            if self._clause_before_delta:
                                for c in new_clauses:
                                    await clause_q.put(c)
                                await self.send_json(
                                    {"type": "llm_delta", "epoch": epoch, "delta": delta}
                                )
                            else:
                                await self.send_json(
                                    {"type": "llm_delta", "epoch": epoch, "delta": delta}
                                )
                                for c in new_clauses:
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
            self._emit_metrics_jsonl(metrics)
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
