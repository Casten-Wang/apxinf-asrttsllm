from __future__ import annotations

import asyncio
import atexit
import base64
import copy
import hashlib
import json
import math
import os
import re
import socket
import uuid
import struct
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx
import numpy as np
import signal
from fastapi import WebSocket

import hint42
from pacing import JitterPrebuffer, PlayoutTracker
from clause_splitter import AdaptiveClauseSplitter
from turn_detector import TurnDetector
from user_steps import render as render_steps


_PAUSED_LLM_PID: Optional[int] = None


def _resume_paused_llm_atexit() -> None:
    """Last-resort SIGCONT so an unexpected gateway exit cannot leave the
    shared LLM process SIGSTOPped forever."""
    global _PAUSED_LLM_PID
    pid = _PAUSED_LLM_PID
    _PAUSED_LLM_PID = None
    if pid and pid > 1:
        try:
            os.kill(pid, signal.SIGCONT)
        except Exception:
            pass


atexit.register(_resume_paused_llm_atexit)


def _request_view(messages):
    if os.getenv("GW_UPDATED_STEPS") != "1":
        return messages
    request = render_steps(messages)
    if request[-1:] != messages[-1:]:
        print("[gw-update] current user step note, messages=%d" % len(request), flush=True)
    return request


DEFAULT_SYSTEM_PROMPT = (
    "你是基于 ApxInf 推理引擎的实时全双工语音助手。请用自然、口语化、简明扼要的中文回答，"
    "不要使用 Markdown 标记、项目符号或过长段落，适合直接朗读。"
)



# Opt-in for deployments without external action tools. Match a single complete
# command, never the normalized ASR hash (which also discards question marks).
_REQUEST = r"(?:请你?|麻烦你?)?(?:帮我|给我|替我|为我)?(?:现在|马上|立刻)?"
_LAMP = (r"(?:(?:客厅|卧室|主卧|次卧|房间|厨房|书房|餐厅|浴室|卫生间|走廊|阳台|门口|玄关)的?)?"
         r"(?:灯|电灯|台灯|吊灯|吸顶灯|床头灯|顶灯|灯光)")
_SWITCH = r"(?:打开|关闭|关掉|开一下|关一下|开|关)"
_HOUR = r"(?:[01]?[0-9]|2[0-3]|[零〇一二两三四五六七八九]|十[一二三四五六七八九]?|二十[一二三]?)"
_MIN = r"(?:[0-5]?[0-9]|[零〇]?[一二三四五六七八九]|[二三四五]?十[一二三四五六七八九]?)"
_CLOCK = (r"(?:(?:今天|明天|后天|每天)?(?:凌晨|早上|早晨|上午|中午|下午|晚上)?|明早|明晚|今晚)"
          rf"(?:{_HOUR}点(?:整|半|一刻|三刻|{_MIN}分)?|(?:[01]?[0-9]|2[0-3])[:：][0-5][0-9])")
_SET = r"(?:设|设置|定|设定)(?:一个|个)?"
# Deliberately omit free-form recipients, quoted content, dictation and drafts.
_TO = (r"给(?:爸爸|妈妈|爸|妈|父亲|母亲|爷爷|奶奶|哥哥|姐姐|弟弟|妹妹|老婆|老公|"
       r"[小老阿][一-龥]|[一-龥]?(?:老师|经理|先生|女士)|1[3-9][0-9]{9})")
_SMS = r"(?:发|发送)(?:一条|条)?短信"
_NO_TOOL_RULES = (
    ("light", rf"(?:{_SWITCH}{_LAMP}|把{_LAMP}{_SWITCH})", "我无法控制灯，请手动开关。"),
    ("alarm", rf"(?:{_SET}(?:{_CLOCK}的?)?闹钟|{_CLOCK}{_SET}闹钟|把闹钟设(?:置)?(?:到|为){_CLOCK})",
     "我无法设置闹钟，请在手机上设置。"),
    ("sms", rf"(?:{_TO}{_SMS}|{_SMS}(?:{_TO})?)", "我无法发送短信，请在手机上发送。"),
)


# Single, explicit integer question. Never normalize punctuation away: a
# quotation, unit, sign, correction, or second request must reach the model.
_CALC_DIGITS = "零一二三四五六七八九"
_CALC_NUMBER = r"(?:0|[1-9][0-9]{0,3}|[零一二三四五六七八九十百千]{1,7})"
_CALC_QUERY = re.compile(
    r"(?:(?:请问|请你|请|麻烦你|麻烦)?(?:帮我|给我)?(?P<ask>计算一下|计算|算一下|算算|算)?)[ ]*"
    rf"(?P<a>{_CALC_NUMBER})[ ]*(?P<op>加上|加|减去|减|乘以|乘|除以|[+＋\-−×*/÷])[ ]*"
    rf"(?P<b>{_CALC_NUMBER})[ ]*(?P<query>(?:等于|是|=|＝)?(?:多少|几)|[=＝])?[？?。！!]?"
)


def _calc_spoken(n: int) -> str:
    """Canonical Mandarin cardinal for the full result range (abs(n) < 10**8)."""
    if n < 0:
        return "负" + _calc_spoken(-n)
    if n == 0:
        return "零"
    high, low = divmod(n, 10000)
    out = _calc_spoken(high) + "万" if high else ""
    gap = False
    for place, unit in ((1000, "千"), (100, "百"), (10, "十"), (1, "")):
        digit, low = divmod(low, place)
        if not digit:
            gap = bool(out)
            continue
        if gap:
            out += "零"
            gap = False
        if out or digit != 1 or place != 10:
            out += _CALC_DIGITS[digit]
        out += unit
    return out


def _calc_operand(token: str) -> Optional[int]:
    # Round-trip rejects shorthand, sequences of digits and malformed units.
    if token.isascii():
        return int(token)
    n = digit = 0
    for char in token:
        if char in _CALC_DIGITS:
            digit = _CALC_DIGITS.index(char)
        else:
            n += (digit or 1) * {"十": 10, "百": 100, "千": 1000}[char]
            digit = 0
    n += digit
    return n if n <= 9999 and _calc_spoken(n) == token else None


def _calculation_reply(text: str) -> Optional[Tuple[str, str]]:
    if not 3 <= len(text) <= 64:
        return None
    match = _CALC_QUERY.fullmatch(text.strip())
    if not match:
        return None
    op = match["op"]
    # A bare numeric range, date, fraction, or dimension is not a request.
    if op in "-−/×*" and not (match["ask"] or match["query"]):
        return None
    left, right = _calc_operand(match["a"]), _calc_operand(match["b"])
    if left is None or right is None:
        return None
    if op in ("加", "加上", "+", "＋"):
        kind, result = "add", left + right
    elif op in ("减", "减去", "-", "−"):
        kind, result = "subtract", left - right
    elif op in ("乘", "乘以", "×", "*"):
        kind, result = "multiply", left * right
    elif op in ("除以", "÷", "/") and right and left % right == 0:
        kind, result = "divide", left // right
    else:
        return None
    return kind, "等于" + _calc_spoken(result) + "。"


def _no_tool_reply(text: str) -> Optional[Tuple[str, str]]:
    text = text.strip()
    if 2 <= len(text) <= 48:
        for action, pattern, reply in _NO_TOOL_RULES:
            if re.fullmatch(rf"{_REQUEST}{pattern}(?:吧)?[。！!.]?", text):
                return action, reply
    return None


def _barge_reply(text: str) -> Optional[Tuple[str, str]]:
    # Only consulted for the voice capture that actually cancelled speech.
    # Keep questions, explanations, negations and mixed requests on the model.
    text = text.strip()
    if not (1 <= len(text) <= 20):
        return None
    if re.fullmatch(r"(?:请|麻烦你)?(?:先)?(?:停|停止|停一下|暂停|别说了|别讲了|(?:算了[，, ]?)?不用(?:说|讲)了|算了|取消)(?:吧)?[。！!.]?", text):
        return "stop", "好的。"
    # In an interruption, acknowledge the homophone without rewriting ASR.
    if re.fullmatch(r"(?:(?:不对[，, ]?)?(?:先)?(?:等等|等一下|稍等|稍等一下)|听一下)[。！!.]?", text):
        return "wait", "好的。"
    return None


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
        self.adopted_epoch: Optional[int] = None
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
        self.llm_active = False
        self.full_reply = ""
        self.llm_ttft_ms: Optional[float] = None
        self.llm_usage: Any = None
        self.kv_request: Dict[str, Any] = {}
        self.llm_error_pre: Optional[BaseException] = None
        self.tts_done_pre = False
        self.tts_error_pre: Optional[BaseException] = None
        self.assistant_chunks: List[str] = []
        # Timing helpers (relative to spec launch / turn_end at adopt).
        self.first_clause_ready_ts: Optional[float] = None
        self.tts_start0_ts: Optional[float] = None
        self.first_pcm_ts: Optional[float] = None
        self.tts_first_ms: Optional[float] = None
        self.first_pcm_text = ""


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
        self._hint42 = hint42.create()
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
        self._use_kv = os.environ.get("APXINF_LLM_KV_REUSE") == "1"
        self._kv_id = uuid.uuid4().hex
        self._kv_turn = 0
        self._resume_audio_ms = max(0, int(os.environ.get("LLM_RESUME_AUDIO_MS", "0")))
        # Decide once, before applying this deployment's environment prompt.
        # A caller-provided custom system prompt always opts out.
        self._barge_route = (_barge_reply if system_prompt == DEFAULT_SYSTEM_PROMPT
                             and os.environ.get("GW_BARGE_REPLY") == "1" else None)
        self._cut_epoch = None
        # Project norm (see root AGENTS.md): every user question must go
        # through the LLM.  Local calculation and canned no-tool answers are
        # deliberately hard-disabled regardless of stale config/env values.
        self._calc = None
        self._no_tool = None
        if os.environ.get("GW_VOICE_BRIEF") == "1" and system_prompt == DEFAULT_SYSTEM_PROMPT:
            system_prompt += (
                "日常问题用一到两句直接回答，用户要求详细说明或指定句数时按要求回答。"
                "记住用户在本次对话中提供的信息，以最新更正为准。"
                "没有工具执行结果时，不要声称已操作设备或已完成现实任务。"
            )
        if system_prompt == DEFAULT_SYSTEM_PROMPT:
            system_prompt = os.environ.get("GW_DIALOGUE_PROMPT") or system_prompt
        if os.environ.get("GW_SPEECH_STYLE") == "1" and system_prompt == DEFAULT_SYSTEM_PROMPT:
            system_prompt = (
                "你是中文语音助手。直接用口语回答，通常一句话，不加客套或追问。"
                "按用户要求的句数和详略作答。记住对话里的事实，以最新更正为准。"
                "用户要求停止或等候时，简短确认后停下。听不清时请对方重复。"
                "你没有联网查询或控制设备的工具，不能声称已经执行。"
            )
        self.system_prompt = system_prompt

        self.epoch: int = 0
        self.state: str = "idle"  # idle | listening | thinking | speaking
        self.history: List[Dict[str, str]] = [{"role": "system", "content": self.system_prompt}]

        self._pcm_tail = np.zeros(0, dtype=np.int16)
        # EDGE_PCM_ALIGN=1 (default OFF): carry a trailing odd PCM byte across
        # arbitrary/truncated WS binary chunks instead of raising in frombuffer.
        self._pcm_byte_tail: bytes = b""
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
        try:
            self._llm_stop_max_s = max(
                self._llm_stop_watchdog_s,
                float(os.environ.get("LLM_STOP_MAX_S", "8.0") or "8.0"),
            )
        except Exception:
            self._llm_stop_max_s = 8.0
        self._gw_llm_temperature = float(os.environ.get("GW_LLM_TEMPERATURE", "0.7"))
        self._gw_llm_top_k = int(os.environ.get("GW_LLM_TOP_K", "20"))
        self._gw_llm_top_p = float(os.environ.get("GW_LLM_TOP_P", "0.8"))
        self._gw_llm_repetition_penalty = float(
            os.environ.get("GW_LLM_REPETITION_PENALTY", "1.05")
        )

        # Tuning parameters (16ms per 256-sample frame @ 16kHz)
        self.vad_onset_frames = int(os.environ.get("VAD_ONSET_FRAMES", "4"))       # ~64 ms
        # Env-gated barge-in guards (both default OFF = legacy instant cut on
        # the first 4 speech frames).  VAD_BARGE_MIN_FRAMES delays a barge-in
        # decision until that many consecutive speech frames are observed
        # (short backchannels/noise blips below this never interrupt TTS).
        # VAD_BARGE_PROB_MIN additionally requires the confirming frame's VAD
        # probability to reach this threshold.
        self._barge_probe = None
        self._barge_log_id = (uuid.uuid4().hex[:12]
                              if os.getenv("VAD_BARGE_ACOUSTIC_LOG") == "1" else None)
        self._barge_log_task = None
        self._probe_barge = os.getenv("VAD_BARGE_INTENT") == "1"
        self._barge_min_frames = max(
            0, int(os.environ.get("VAD_BARGE_MIN_FRAMES", "0") or "0")
        )
        self._barge_semantic_log = os.getenv("VAD_BARGE_SEMANTIC_LOG") == "1"
        self._barge_prob_min = float(
            os.environ.get("VAD_BARGE_PROB_MIN", "0") or "0"
        )
        # Env-gated server-side echo guard (default OFF): suppress mic frames
        # that correlate with recently transmitted assistant PCM while the
        # assistant is thinking/speaking.  Prevents an acoustic loopback /
        # leakback path from triggering a speech barge-in against the
        # assistant's own voice.  Correlation is scale-invariant so attenuated
        # echo (-12/-20 dB) is still detected.
        #
        # v4 detector: same v3 full+half+position-lock correlation, but the
        # assistant reference ring is materialized on a virtual real-time
        # playout timeline instead of being appended at TTS send time.  TTS
        # streams faster than real time (observed lead up to ~0.9 s on a single
        # reply), so appending at send time pushed the actually-heard echo out
        # of the 900 ms search window and caused long uncorrelated gaps.  The
        # ring now mirrors sequential client playback (start = send + 20 ms or
        # previous playout end, silence inserted on underrun), so echo stays
        # aligned within the search window regardless of TTS lead.
        # Requires BARGE_IN_ECHO_GUARD=1; all tuning knobs are env-gated with
        # safe defaults and default-OFF behavior is unchanged.
        self._echo_guard = os.environ.get("BARGE_IN_ECHO_GUARD", "0") == "1"
        self._echo_corr_min = float(
            os.environ.get("BARGE_IN_ECHO_CORR_MIN", "0.95") or "0.95"
        )
        self._echo_half_min = float(
            os.environ.get("BARGE_IN_ECHO_HALF_MIN", "0.98") or "0.98"
        )
        self._echo_weak_min = float(
            os.environ.get("BARGE_IN_ECHO_WEAK_MIN", "0.40") or "0.40"
        )
        self._echo_half_weak_min = float(
            os.environ.get("BARGE_IN_ECHO_HALF_WEAK_MIN", "0.55") or "0.55"
        )
        self._echo_ring_ms = max(300, int(float(os.environ.get("BARGE_IN_ECHO_RING_MS", "2500") or "2500")))
        self._echo_search_ms = max(64, int(float(os.environ.get("BARGE_IN_ECHO_SEARCH_MS", "900") or "900")))
        self._echo_win_ms = max(16, int(float(os.environ.get("BARGE_IN_ECHO_WIN_MS", "32") or "32")))
        self._echo_min_consec = max(1, int(float(os.environ.get("BARGE_IN_ECHO_MIN_CONSEC", "2") or "2")))
        self._echo_lag_tol = max(1, int(float(os.environ.get("BARGE_IN_ECHO_LAG_TOL", "192") or "192")))
        self._echo_weak_tol = max(1, int(float(os.environ.get("BARGE_IN_ECHO_WEAK_TOL", "384") or "384")))
        self._echo_bridge_frames = max(0, int(float(os.environ.get("BARGE_IN_ECHO_BRIDGE_FRAMES", "4") or "4")))
        self._echo_tail_s = max(0.0, float(os.environ.get("BARGE_IN_ECHO_TAIL_S", "0.6") or "0.6"))
        self._echo_debug = os.environ.get("BARGE_IN_ECHO_DEBUG", "0") == "1"
        self._echo_ring = np.zeros(0, dtype=np.float32)
        self._echo_last_ts = 0.0
        self._echo_max_lag_s = self._echo_ring_ms / 1000.0 + 0.5
        self._echo_win = self._echo_win_ms * 16
        self._echo_half = max(64, self._echo_win // 2)
        if self._echo_half * 2 > self._echo_win:
            self._echo_win = self._echo_half * 2
        self._echo_mic = np.zeros(0, dtype=np.float32)
        self._echo_streak = 0
        self._echo_miss = 0
        self._echo_lock = False
        self._echo_last_pos = -1
        self._echo_total = 0
        self._echo_cache = None
        self._echo_playout = os.environ.get("BARGE_IN_ECHO_PLAYOUT", "1") == "1"
        self._echo_play_end = 0.0
        self._echo_pending = []
        self._echo_mat_t = None
        self.vad_hangover_frames = int(os.environ.get("VAD_HANGOVER_FRAMES", "18"))  # ~288 ms
        self.max_wait_frames = int(os.environ.get("VAD_MAX_WAIT_FRAMES", "62"))    # ~1000 ms
        # Keep both VAD caps bounded. Long turns are split only at the ASR
        # boundary, before any speculative or final HTTP request is sent.
        self._asr_long_turn = os.environ.get("ASR_LONG_TURN") == "1"
        self._prefix_enabled = self._asr_long_turn and os.getenv("ASR_EARLY_PREFIX") == "1"
        self._prefix_task = None
        # Qwen3-ASR accepts at most 30 s per request. The default single
        # request path finalizes early. Opting in permits up to 36 s of
        # continuous speech or buffered audio, including internal pauses.
        self.max_speech_frames = max(
            1,
            int(
                (36.0 if self._asr_long_turn else float(os.environ.get("VAD_MAX_SPEECH_SECONDS", "28")))
                * 16000.0
                / max(1, self.td.hop_size)
            ),
        )
        # EDGE_MAX_BUFFER_SECONDS>0 (default OFF/0): also cap TOTAL buffered
        # utterance duration (speech + internal pauses/pre-roll), not only the
        # speech-frame count, so pause-heavy >=30s audio cannot exceed the ASR
        # request limit.  Trigger="edge_max_buffer".
        try:
            edge_max_buf_seconds = float(
                os.environ.get("EDGE_MAX_BUFFER_SECONDS", "0") or "0"
            )
        except Exception:
            edge_max_buf_seconds = 0.0
        if self._asr_long_turn:
            edge_max_buf_seconds = 36.0
        self._edge_max_buf_seconds = edge_max_buf_seconds if edge_max_buf_seconds > 0 else 0.0
        self._edge_max_buf_frames = (
            max(
                1,
                int(
                    self._edge_max_buf_seconds
                    * 16000.0
                    / max(1, self.td.hop_size)
                ),
            )
            if self._edge_max_buf_seconds > 0
            else 0
        )
        self._buf_total_frames = 0
        # EDGE_NOISE_GUARD=1 (default OFF): reject steady broadband noise
        # (e.g. -40 dBFS white noise) before provisional ASR / turn start so a
        # VAD false positive cannot trigger a hallucinated ASR/LLM/TTS turn.
        self._edge_noise_guard = os.environ.get("EDGE_NOISE_GUARD", "0") == "1"
        self._edge_noise_latched = False
        # EDGE_TTS_PREBUFFER_MS (default 0 = OFF): hold initial turn audio until
        # this much PCM is buffered before sending the first chunk.  Trades
        # TTFA (roughly +N ms) for gap tolerance on multi-clause replies.
        try:
            self._edge_tts_prebuffer_ms = max(
                0.0, float(os.environ.get("EDGE_TTS_PREBUFFER_MS", "0") or "0")
            )
        except Exception:
            self._edge_tts_prebuffer_ms = 0.0
        if self._edge_tts_prebuffer_ms > 0.0:
            print(
                "[gw] EDGE_TTS_PREBUFFER_MS=%.1f" % self._edge_tts_prebuffer_ms,
                flush=True,
            )
        # Joint68 adaptive reserve prebuffer: wait only until the producer has
        # jitter_target_ms of wall-clock headroom relative to the first chunk,
        # instead of waiting for a full legacy amount threshold.
        # 0 = disabled (legacy EDGE_TTS_PREBUFFER_MS behaviour).
        try:
            self._edge_tts_jitter_target_ms = max(
                0.0,
                float(os.environ.get("EDGE_TTS_JITTER_TARGET_MS", "0") or "0"),
            )
        except Exception:
            self._edge_tts_jitter_target_ms = 0.0
        if self._edge_tts_jitter_target_ms > 0.0:
            print(
                "[gw] EDGE_TTS_JITTER_TARGET_MS=%.1f"
                % self._edge_tts_jitter_target_ms,
                flush=True,
            )
        # Joint68 lead-aware LLM resume: while the LLM is held paused for a
        # clause's TTS, resume it once the client-side playout cushion already
        # covers this threshold so the next clause's LLM tokens are ready before
        # the current audio drains. 0 = disabled (resume at clause end).
        try:
            self._llm_resume_lead_ms = max(
                0.0, float(os.environ.get("LLM_RESUME_LEAD_MS", "0") or "0")
            )
        except Exception:
            self._llm_resume_lead_ms = 0.0
        if self._llm_resume_lead_ms > 0.0:
            print(
                "[gw] LLM_RESUME_LEAD_MS=%.1f" % self._llm_resume_lead_ms,
                flush=True,
            )
        self._playout_est = PlayoutTracker()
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
        # Joint70 lookahead across clauses: while one clause is being
        # synthesized, let the LLM run only long enough to produce the next
        # clause, then SIGSTOP it again.  This removes the clause-boundary
        # dead time caused by holding the LLM for the whole clause without
        # letting it contend with TTS for the whole turn.
        self._llm_lookahead = os.environ.get("LLM_LOOKAHEAD_CLAUSE", "0") == "1"
        if self._llm_lookahead and self.llm_stop_path:
            print("[gw] LLM_LOOKAHEAD_CLAUSE=1", flush=True)
        self._llm_paused = False
        self._llm_paused_pid: Optional[int] = None
        self._llm_paused_since: float = 0.0
        self._llm_watchdog: Any = None
        # Round 4 cooperative 1-token-per-TTS-chunk LLM pacing (opt-in).
        self._llm_pace_tokens_per_chunk = max(
            0, int(os.environ.get("LLM_PACE_TOKENS_PER_CHUNK", "0") or "0")
        )
        self._llm_pace_budget: int = 0
        self._spec_llm_done: bool = False
        if self._llm_pace_tokens_per_chunk > 0 and self._llm_stop_hold_clause and self.llm_stop_path:
            print(
                "[gw] LLM_PACE_TOKENS_PER_CHUNK=%d" % self._llm_pace_tokens_per_chunk,
                flush=True,
            )
        # Round 4 VAD dither floor, speech-return hysteresis, early quiet-tail
        # ASR launch, optional active-speech GPU DVFS warmup, and boundary fade.
        self._vad_energy_floor = max(
            0.0, float(os.environ.get("VAD_ENERGY_FLOOR_RMS", "0.0") or "0.0")
        )
        self._vad_speech_return_frames = max(
            1, int(os.environ.get("VAD_SPEECH_RETURN_FRAMES", "1") or "1")
        )
        self._vad_quiet_tail_launch_frames = max(
            0, int(os.environ.get("VAD_QUIET_TAIL_LAUNCH_FRAMES", "0") or "0")
        )
        self._asr_speech_warmup_ms = max(
            0.0, float(os.environ.get("ASR_SPEECH_WARMUP_MS", "0.0") or "0.0")
        )
        self._tts_boundary_fade_samples = max(
            0, int(os.environ.get("TTS_BOUNDARY_FADE_SAMPLES", "0") or "0")
        )
        self._asr_inflight: int = 0
        self._utt_peak_rms: float = 0.0
        self._resume_speech_frames: int = 0
        self._quiet_tail_frames: int = 0
        self._spec_noise_ok: bool = False
        self._spec_asr_buf_frames: int = 0
        self._spec_asr_peak_rms: float = 0.0
        self._last_gpu_warmup_ts: float = 0.0
        self._warmup_inflight: bool = False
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
        turns = min(32, max(1, int(os.environ.get("GW_HISTORY_TURNS", "10"))))
        if len(hist) > 2 * turns + 1:
            hist = [hist[0]] + hist[-2 * turns:]
        if not hist:
            return hist
        system_msg = hist[0]
        rest = list(hist[1:])
        total = sum(len(m.get("content") or "") for m in rest)
        while len(rest) > 1 and total > budget_chars:
            dropped = rest.pop(0)
            total -= len(dropped.get("content") or "")
        while rest and rest[0].get("role") == "assistant":
            rest.pop(0)
        return [system_msg] + rest

    async def close(self) -> None:
        if self._hint42:
            self._hint42.items.clear()
        self._hint42 = None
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

    def _echo_reset_track(self) -> None:
        self._echo_streak = 0
        self._echo_miss = 0
        self._echo_lock = False
        self._echo_last_pos = -1

    def _echo_append_audio(self, pcm_bytes: bytes, sr: int) -> None:
        if not self._echo_guard or not pcm_bytes or sr <= 0:
            return
        try:
            arr = np.frombuffer(pcm_bytes, dtype="<i2").astype(np.float32) / 32768.0
            if sr != 16000 and len(arr) > 1:
                n_out = int(round(len(arr) * 16000.0 / float(sr)))
                if n_out <= 0:
                    return
                x = np.arange(n_out, dtype=np.float32) * (float(sr) / 16000.0)
                arr = np.interp(
                    x, np.arange(len(arr), dtype=np.float32), arr
                ).astype(np.float32)
            if len(arr) == 0:
                return
            now = time.perf_counter()
            if self._echo_playout:
                if self._echo_mat_t is None:
                    self._echo_mat_t = now
                dur = len(arr) / 16000.0
                if self._echo_play_end <= now + 0.02:
                    start = now + 0.02
                else:
                    start = self._echo_play_end
                end = start + dur
                self._echo_play_end = end
                self._echo_pending.append([start, end, arr])
                self._echo_last_ts = now
                self._echo_cache = None
                return
            ring = np.concatenate([self._echo_ring, arr])
            self._echo_total += len(arr)
            max_len = int(self._echo_ring_ms * 16)
            if len(ring) > max_len:
                ring = ring[-max_len:]
            self._echo_ring = ring.astype(np.float32, copy=False)
            self._echo_last_ts = now
            self._echo_cache = None
        except Exception:
            return

    def _echo_materialize(self, now: float, frame_len: int) -> None:
        if not self._echo_playout:
            return
        if self._echo_mat_t is None:
            self._echo_mat_t = now
            return
        target = max(self._echo_mat_t + frame_len / 16000.0, now)
        if target - self._echo_mat_t > self._echo_ring_ms / 1000.0 + 1.0:
            self._echo_ring = np.zeros(0, dtype=np.float32)
            self._echo_total = 0
            self._echo_cache = None
            self._echo_pending = [seg for seg in self._echo_pending if seg[1] > target]
            self._echo_reset_track()
            self._echo_mat_t = target
            return
        n_new = int(round((target - self._echo_mat_t) * 16000.0))
        if n_new <= 0:
            return
        buf = np.zeros(n_new, dtype=np.float32)
        keep = []
        for seg in self._echo_pending:
            s, e, arr = seg
            if e <= self._echo_mat_t:
                continue
            keep.append(seg)
            ov_s = max(s, self._echo_mat_t)
            ov_e = min(e, target)
            if ov_e <= ov_s:
                continue
            i0 = int(round((ov_s - s) * 16000.0))
            i1 = int(round((ov_e - s) * 16000.0))
            i0 = max(0, min(len(arr), i0))
            i1 = max(0, min(len(arr), i1))
            j0 = int(round((ov_s - self._echo_mat_t) * 16000.0))
            j0 = max(0, min(n_new, j0))
            m = min(i1 - i0, n_new - j0)
            if m > 0:
                buf[j0 : j0 + m] = arr[i0 : i0 + m]
        self._echo_pending = keep
        self._echo_mat_t = target
        ring = np.concatenate([self._echo_ring, buf])
        self._echo_total += n_new
        max_len = int(self._echo_ring_ms * 16)
        if len(ring) > max_len:
            ring = ring[-max_len:]
        self._echo_ring = ring.astype(np.float32, copy=False)
        self._echo_cache = None

    def _echo_local_corr(
        self,
        r: np.ndarray,
        w_half: np.ndarray,
        ring_base: int,
        h: np.ndarray,
        abs_lo: int,
        abs_hi: int,
    ) -> Tuple[float, int]:
        half = len(h)
        a0 = max(0, int(abs_lo - ring_base))
        a1 = min(len(r) - half, int(abs_hi - ring_base))
        if a1 < a0:
            return (0.0, -1)
        hn = float(np.sqrt(np.dot(h, h)))
        if hn < 1e-3:
            return (0.0, -1)
        seg = r[a0 : a1 + half]
        dots = np.correlate(seg, h, "valid")
        vals = dots / (w_half[a0 : a1 + 1] * hn + 1e-6)
        j = int(np.argmax(vals))
        return (float(vals[j]), int(ring_base + a0 + j))

    def _is_assistant_echo(self, frame_s16: np.ndarray) -> bool:
        if not self._echo_guard:
            return False
        try:
            f = frame_s16.astype(np.float32)
            frame_len = len(f)
            now = time.perf_counter()
            play_active = (
                self._echo_play_end > 0.0
                and now <= self._echo_play_end + max(self._echo_tail_s, 0.3)
            )
            recent_send = (
                self._echo_tail_s > 0.0
                and self._echo_last_ts > 0.0
                and (now - self._echo_last_ts) <= self._echo_tail_s
            )
            active = self.state in ("thinking", "speaking") or play_active or recent_send
            max_lag = max(
                self._echo_max_lag_s,
                (self._echo_play_end - self._echo_last_ts) + 1.0,
            )
            if active:
                self._echo_materialize(now, frame_len)
            if len(self._echo_mic) == 0:
                mic = f.copy()
            else:
                mic = np.concatenate([self._echo_mic, f])
            if len(mic) > self._echo_win:
                mic = mic[-self._echo_win :]
            self._echo_mic = mic
            if len(self._echo_ring) < self._echo_win or len(mic) < self._echo_win:
                self._echo_reset_track()
                return False
            if not active or (self._echo_last_ts > 0.0 and (now - self._echo_last_ts) > max_lag):
                self._echo_reset_track()
                return False
            mnorm = float(np.sqrt(np.dot(mic, mic)))
            if mnorm < 1e-3:
                self._echo_reset_track()
                return False
            max_search = max(self._echo_win, self._echo_search_ms * 16)
            r = self._echo_ring[-max_search:] if len(self._echo_ring) > max_search else self._echo_ring
            if len(r) < self._echo_win:
                self._echo_reset_track()
                return False
            ring_base = int(self._echo_total - len(r))
            win = self._echo_win
            half = self._echo_half
            cache = self._echo_cache
            if cache is None or cache[0] != len(r) or cache[1] != self._echo_total:
                nfft = 1
                while nfft < len(r) + win:
                    nfft <<= 1
                fr = np.fft.rfft(r, nfft)
                e = np.concatenate([[0.0], np.cumsum(r.astype(np.float64) ** 2)])
                wf = np.sqrt(np.maximum(e[win:] - e[:-win], 1e-12))
                wh = np.sqrt(np.maximum(e[half:] - e[:-half], 1e-12))
                cache = (len(r), self._echo_total, nfft, fr, wf, wh)
                self._echo_cache = cache
            _, _, nfft, fr, wf, wh = cache
            n_valid = len(r) - win + 1
            fm = np.fft.rfft(mic, nfft)
            corr = np.fft.irfft(fr * np.conj(fm), nfft)[:n_valid]
            cc = corr / (wf * mnorm + 1e-6)
            k = int(np.argmax(cc))
            cfull = float(cc[k])
            pos_full = int(ring_base + k)
            pred_start = (
                self._echo_last_pos + frame_len if self._echo_last_pos >= 0 else -1
            )
            pred_h1 = pred_start
            pred_h2 = (
                self._echo_last_pos + frame_len + half
                if self._echo_last_pos >= 0
                else -1
            )
            strong_full = False
            if cfull >= self._echo_corr_min and (
                pred_start < 0 or abs(pos_full - pred_start) <= self._echo_lag_tol
            ):
                strong_full = True
            h1c = 0.0
            h2c = 0.0
            a1 = -1
            a2 = -1
            if pred_start >= 0:
                h1 = mic[:half]
                h2 = mic[half:]
                h1c, a1 = self._echo_local_corr(
                    r, wh, ring_base, h1,
                    pred_h1 - self._echo_weak_tol, pred_h1 + self._echo_weak_tol,
                )
                h2c, a2 = self._echo_local_corr(
                    r, wh, ring_base, h2,
                    pred_h2 - self._echo_weak_tol, pred_h2 + self._echo_weak_tol,
                )
            strong_half = False
            if (
                not strong_full
                and h1c >= self._echo_half_min
                and h2c >= self._echo_half_min
                and a1 >= 0
                and a2 >= 0
                and abs(a1 - pred_h1) <= self._echo_lag_tol
                and abs(a2 - pred_h2) <= self._echo_lag_tol
                and abs((a2 - a1) - half) <= max(self._echo_lag_tol, half)
            ):
                strong_half = True
            strong = strong_full or strong_half
            if strong_full:
                new_pos = pos_full
            elif strong_half:
                new_pos = a1
            else:
                new_pos = -1
            weak_hit = False
            weak_mode = ""
            if (
                not strong
                and self._echo_lock
                and pred_start >= 0
                and self._echo_miss < self._echo_bridge_frames
            ):
                if cfull >= self._echo_weak_min and abs(pos_full - pred_start) <= self._echo_weak_tol:
                    weak_hit = True
                    weak_mode = "f"
                    new_pos = pos_full
                elif a2 >= 0 and h2c >= self._echo_half_weak_min and abs(a2 - pred_h2) <= self._echo_weak_tol:
                    weak_hit = True
                    weak_mode = "h2"
                    new_pos = a2 - half
                elif a1 >= 0 and h1c >= self._echo_half_weak_min and abs(a1 - pred_h1) <= self._echo_weak_tol:
                    weak_hit = True
                    weak_mode = "h1"
                    new_pos = a1
            mode = "reset"
            if strong:
                if pred_start >= 0 and new_pos >= 0 and abs(new_pos - pred_start) <= self._echo_lag_tol:
                    self._echo_streak += 1
                else:
                    self._echo_streak = 1
                self._echo_last_pos = new_pos
                self._echo_miss = 0
                self._echo_lock = True
                mode = "strongF" if strong_full else "strongH"
                if strong_full and strong_half:
                    mode = "strongFH"
            elif weak_hit:
                self._echo_miss += 1
                if new_pos >= 0:
                    self._echo_last_pos = new_pos
                mode = "weak_" + weak_mode
            else:
                self._echo_reset_track()
            suppressed = (strong and self._echo_streak >= self._echo_min_consec) or weak_hit
            if self._echo_debug:
                print(
                    "[gw-echo] corr=%.3f h1=%.3f h2=%.3f threshold=%.2f pos=%d pred=%d consec=%d miss=%d mode=%s suppressed=%d"
                    % (
                        cfull,
                        h1c,
                        h2c,
                        self._echo_corr_min,
                        pos_full,
                        pred_start,
                        self._echo_streak,
                        self._echo_miss,
                        mode,
                        int(suppressed),
                    ),
                    flush=True,
                )
            return bool(suppressed)
        except Exception:
            self._echo_reset_track()
            return False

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
                # A failed final write cannot commit conversation history.
                if payload.get("type") == "llm_final":
                    raise

    def _send_json_bg(self, payload: Dict[str, Any]) -> None:
        """Send a non-critical JSON event without blocking the audio path."""
        task = asyncio.create_task(self.send_json(payload))
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    async def send_audio(self, pcm_bytes: bytes, sample_rate: int, epoch: int, clause_idx: int) -> bool:
        async with self._ws_lock:
            if epoch != self.epoch:
                return False
            try:
                # 8-byte header: [epoch: u32][sample_rate: u32] + s16le PCM
                header = struct.pack("<II", int(epoch), int(sample_rate))
                await self.ws.send_bytes(header + pcm_bytes)
            except Exception:
                return False
            if epoch != self.epoch:
                return False
            if self._echo_guard:
                self._echo_append_audio(pcm_bytes, sample_rate)
            now_audio = time.perf_counter()
            lead_ms = self._playout_est.add(
                pcm_bytes, sample_rate, epoch, now_audio
            )
            if (
                self._llm_resume_lead_ms > 0.0
                and self._llm_paused
                and epoch == self.epoch
                and lead_ms >= self._llm_resume_lead_ms
            ):
                self._resume_llm()
            return True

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
            self._kv_id = uuid.uuid4().hex
            self._kv_turn = 0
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
        edge_ws_guard = os.environ.get("EDGE_WS_GUARD", "0") == "1"
        if edge_ws_guard and not isinstance(msg, dict):
            return
        mtype = msg.get("type")
        if mtype == "reset":
            if self._hint42:
                self._hint42.items.clear()
            self._hint42 = hint42.create()
            self.epoch += 1
            await self._cancel_active("reset")
            await self._drop_spec(reason="reset")
            self._kv_id = uuid.uuid4().hex
            self._kv_turn = 0
            self.history = [{"role": "system", "content": self.system_prompt}]
            if os.environ.get("EDGE_PCM_ALIGN", "0") == "1":
                self._pcm_byte_tail = b""
            self._reset_vad_buffers()
            await self._set_state("idle")
        elif mtype == "barge_in":
            self.epoch += 1
            self._discard_prefix()
            await self._cancel_active("client_barge_in")
            await self._drop_spec(reason="client_barge_in")
            await self._set_state("listening")
        elif mtype == "text_turn":
            # Direct text input (useful for CLI/web text fallback or debugging)
            raw_text = msg.get("text")
            if edge_ws_guard and not isinstance(raw_text, str):
                raw_text = ""
            text = (raw_text or "").strip()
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

    def _kv_request(self) -> Dict[str, Any]:
        # Allocate per HTTP request including discarded speculation. A gap
        # causes a cache miss, never reuse the state of a cancelled request.
        if not self._use_kv:
            return {}
        self._kv_turn += 1
        return {"kv_session_id": self._kv_id, "kv_turn": self._kv_turn,
                "kv_reset": self._kv_turn == 1}

    def _abort_kv_request(self, key: Dict[str, Any]) -> None:
        # Late teardown must not invalidate another turn or a newer session.
        if (key.get("kv_session_id") == self._kv_id
                and key.get("kv_turn") == self._kv_turn):
            self._kv_id = uuid.uuid4().hex
            self._kv_turn = 0

    def _audio_history_current(self, epoch, key, spec=None) -> bool:
        # Finalization advances the epoch when adopting a shadow turn. Check
        # the adopted epoch and the live object, not the pre-adoption epoch.
        task = asyncio.current_task()
        if (epoch != self.epoch or task is None or self._active_task is not task
                or getattr(task, "cancelling", lambda: 0)()):
            return False
        if spec is not None and not self._spec_alive(spec):
            return False
        return not self._use_kv or (
            key.get("kv_session_id") == self._kv_id and key.get("kv_turn") == self._kv_turn
        )

    def _record_audio_notice(self, pending, key) -> None:
        # The UI may show the full LLM text. History must not assert what
        # the listener heard. Keep the latest user/notice together even when
        # a long user message alone consumed the character budget.
        notice = {"role": "assistant", "content": "【系统状态】语音回复未播全或未确认播完。"}
        budget = max(1500, len(pending[-1]["content"]) + len(notice["content"]))
        self.history = self._trim_history_copy([*pending, notice], budget_chars=budget)
        # Invalidate before another task can read the changed prompt. The
        # uncommitted KV cleanup in finally remains idempotent and keyed.
        self._abort_kv_request(key)

    def _pause_llm(self) -> bool:
        """SIGSTOP the LLM so the first TTS window runs without contention."""
        global _PAUSED_LLM_PID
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
            self._llm_paused_since = time.perf_counter()
            _PAUSED_LLM_PID = pid
            if self._trace:
                self._trc("llm_sigstop", pid=pid)
            # Watchdog: never leave the LLM stopped if the clause dies early.
            try:
                self._llm_watchdog = asyncio.get_running_loop().call_later(
                    self._llm_stop_watchdog_s, self._resume_llm
                )
            except Exception:
                self._resume_llm()
                return False
            return True
        except Exception:
            return False

    def _refresh_llm_watchdog(self) -> None:
        if not self._llm_paused:
            return
        try:
            remaining = self._llm_stop_max_s - (
                time.perf_counter() - self._llm_paused_since
            )
            if remaining <= 0.0:
                self._resume_llm()
                return
            if self._llm_watchdog is not None:
                self._llm_watchdog.cancel()
            self._llm_watchdog = asyncio.get_running_loop().call_later(
                min(self._llm_stop_watchdog_s, remaining), self._resume_llm
            )
        except Exception:
            pass

    async def _llm_watchdog_keepalive(self) -> None:
        interval = max(0.25, min(1.0, self._llm_stop_watchdog_s * 0.25))
        try:
            while self._llm_paused:
                elapsed = time.perf_counter() - self._llm_paused_since
                if elapsed >= self._llm_stop_max_s:
                    self._resume_llm()
                    break
                await asyncio.sleep(interval)
                if self._llm_paused:
                    if (time.perf_counter() - self._llm_paused_since
                            >= self._llm_stop_max_s):
                        self._resume_llm()
                        break
                    self._refresh_llm_watchdog()
        except asyncio.CancelledError:
            raise

    def _resume_llm(self) -> None:
        global _PAUSED_LLM_PID
        if self._llm_watchdog is not None:
            self._llm_watchdog.cancel()
            self._llm_watchdog = None
        if not self._llm_paused:
            return
        self._llm_paused = False
        pid = self._llm_paused_pid
        self._llm_paused_pid = None
        if _PAUSED_LLM_PID == pid:
            _PAUSED_LLM_PID = None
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
            if spec.llm_task is not None:
                self._kv_id = uuid.uuid4().hex
                self._kv_turn = 0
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

    @staticmethod
    def _asr_valley(audio_s16: np.ndarray) -> int:
        """Find a quiet 80 ms window near the midpoint of a 28–36 s turn."""
        # At 16 kHz search +/-4 s in 10 ms steps. Each side is then 10–22 s.
        mid = len(audio_s16) // 2
        radius, half = 4 * 16000, 640
        region = audio_s16[mid-radius-half:mid+radius+half]
        # Widen before squaring, including -32768. Rolling window sums keep
        # work bounded even when the speaker never pauses.
        prefix = np.empty(len(region)+1, dtype=np.int64)
        prefix[0] = 0
        np.cumsum(np.square(region, dtype=np.int64), out=prefix[1:])
        energy = prefix[2*half::160] - prefix[:-2*half:160]
        low = energy.min()
        if low and low * 2 >= np.median(energy):
            return mid
        # Among windows within 3 dB of the quietest, prefer a balanced cut.
        candidates = np.flatnonzero(energy <= low * 2)
        offsets = candidates * 160 - radius
        return mid + int(offsets[np.argmin(np.abs(offsets))])

    def _discard_prefix(self) -> None:
        task = getattr(self, "_prefix_task", None)
        self._prefix_task = None
        if task is not None and not task.done():
            task.cancel()

    def _start_prefix(self) -> None:
        # Only after the turn already needs two ASR calls. Never finalize or
        # start the language model using just the prefix. Keep only one result.
        if self._prefix_task is not None or self._spec_task is not None:
            return
        n = 28 * 16000
        if len(self._speech_buf) * self.td.hop_size < n:
            return
        audio = np.concatenate(self._speech_buf)[:n]
        cut = self._asr_valley(audio)
        # Do not anchor a future segment boundary in continuous speech.
        if np.mean(np.square(audio[cut-640:cut+640], dtype=np.float64)) > 180**2:
            return
        pcm = audio[:cut].copy()
        async def recognize():
            try:
                started = time.perf_counter()
                data = await self._post_asr_chunk(pcm)
                if (data.get("text") or "").strip() and data.get("stopped_reason") == "eos":
                    return pcm, data, round((time.perf_counter()-started)*1000,2)
            except Exception:
                pass
            return None
        task = self._prefix_task = asyncio.create_task(recognize())
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    async def _post_asr(self, audio_s16: np.ndarray, prefix=None) -> Dict[str, Any]:
        """Submit one logical turn using the existing raw/JSON transport."""
        if self._asr_long_turn and len(audio_s16) >= 28 * 16000:
            if len(audio_s16) > 36 * 16000:
                raise ValueError("ASR turn exceeds 36 s")
            cached = None
            if prefix is not None:
                # Propagate cancellation to pending work as well as the suffix.
                # A later speculative request can recompute a cancelled prefix.
                value, = await asyncio.gather(prefix, return_exceptions=True)
                if isinstance(value, tuple) and np.array_equal(value[0], audio_s16[:len(value[0])]):
                    cached = value
            cut = len(cached[0]) if cached else self._asr_valley(audio_s16)
            segments, texts = [], []
            # No overlap. The second request always consumes the full suffix.
            for part in (audio_s16[:cut], audio_s16[cut:]):
                started = time.perf_counter()
                reuse = cached is not None and not segments
                data = cached[1] if reuse else await self._post_asr_chunk(part)
                segment = {
                    "samples": len(part),
                    **({"early_prefix_ms": cached[2]} if reuse else {}),
                    "wall_ms": round((time.perf_counter() - started) * 1000, 2),
                    "asr_ms": float(data["asr_ms"]),
                    "valid_tokens": int(data["valid_tokens"]),
                    "stopped_reason": data["stopped_reason"],
                }
                if self._trace:
                    self._trc("asr_segment", index=len(segments), **segment)
                text = (data.get("text") or "").strip()
                if not text or segment["stopped_reason"] != "eos":
                    # In particular, don't answer a truncated request that may
                    # lack the speaker's final correction or negation.
                    raise ValueError(f"Incomplete long ASR segment {len(segments)+1}")
                segments.append(segment)
                texts.append(text)
            # Preserve Chinese text and punctuation. Keep consecutive Latin
            # words separate without inserting spaces into Chinese or numbers.
            sep = " " if re.search(r"[a-zA-Z]$", texts[0]) and re.match(r"[a-zA-Z]", texts[1]) else ""
            return {
                "text": sep.join(texts),
                "asr_ms": round(sum(s["asr_ms"] for s in segments), 2),
                "valid_tokens": sum(s["valid_tokens"] for s in segments),
                "stopped_reason": "eos",
                "asr_segments": segments,
            }
        return await self._post_asr_chunk(audio_s16)

    async def _post_asr_chunk(self, audio_s16: np.ndarray) -> Dict[str, Any]:
        """Submit ASR audio; optional raw PCM body with legacy JSON fallback."""
        self._asr_inflight += 1
        try:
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
        finally:
            self._asr_inflight = max(0, self._asr_inflight - 1)

    async def _warmup_asr_gpu(self) -> None:
        if self._asr_inflight > 0 or self._warmup_inflight:
            return
        self._warmup_inflight = True
        try:
            await self._client.post(f"{self.asr_url}/warmup_stage", timeout=0.5)
        except Exception:
            pass
        finally:
            self._warmup_inflight = False

    async def _spec_asr(self, audio_s16: np.ndarray, prefix=None) -> Optional[Dict[str, Any]]:
        try:
            t0 = time.perf_counter()
            data = await self._post_asr(audio_s16, prefix) if prefix is not None else await self._post_asr(audio_s16)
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
            "告诉我", "查一下", "说说", "讲讲", "列举", "推荐",
        )
        # Allow a short general Chinese manner/constraint prefix (e.g.
        # "用一句话介绍一下你自己" -> "介绍一下你自己") without lookup tables.
        req_alt = "|".join(request_starts)
        is_request = core.startswith(request_starts) or bool(
            re.match(
                rf"^(?:(?:用|按|以)[^，,。！？!?]{{1,6}}?|简单|详细|简要|快速)(?:{req_alt})",
                core,
            )
        )
        if os.getenv("VAD_COMPLETE_COMMAND") == "1" and is_request:
            # Closed verb complements tolerate a shorter wait than arbitrary
            # requests. Keep lists, fronted conditions and bare objects slow.
            if re.search(r"(?:打开|关掉|关闭|开启|暂停|停止|继续|取消|记下|记住|调高|调低|静音|恢复|重播|重来|读一遍|再说一次)(?:一下|吧)?$", core):
                return "command", min(18, self._text_ep_request_frames)
        if is_request:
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

    @staticmethod
    def _edge_noise_metrics(audio_s16: np.ndarray) -> Tuple[float, float, int]:
        """Return (median spectral flatness, median ZCR, active frames).

        Frames are 32 ms (512 samples) with 16 ms hop over non-silent frames
        (RMS >= -50 dBFS) so digital silence / low-level tails do not skew the
        statistic.  Harmonic speech has median flatness <= ~0.02 while steady
        white noise is ~0.55 with ZCR ~0.5.
        """
        x = audio_s16.astype(np.float32) / 32768.0
        fl, hop = 512, 256
        if len(x) < fl:
            return -1.0, -1.0, 0
        try:
            frames = np.lib.stride_tricks.sliding_window_view(x, fl)[::hop]
        except Exception:
            return -1.0, -1.0, 0
        if len(frames) > 512:
            sel = np.linspace(0, len(frames) - 1, 512).astype(np.int64)
            frames = frames[sel]
        rms = np.sqrt(np.mean(frames * frames, axis=1))
        active = rms >= 10.0 ** (-50.0 / 20.0)
        n = int(np.count_nonzero(active))
        if n < 3:
            return -1.0, -1.0, n
        fr = frames[active]
        win = np.hanning(fl).astype(np.float32)
        p = np.abs(np.fft.rfft(fr * win, axis=1)) ** 2
        flat = np.exp(np.mean(np.log(p + 1e-20), axis=1)) / (
            np.mean(p, axis=1) + 1e-20
        )
        zcr = np.mean(np.abs(np.diff(np.sign(fr), axis=1)) > 0, axis=1)
        return float(np.median(flat)), float(np.median(zcr)), n

    def _edge_is_noise_like(self, audio_s16: np.ndarray) -> Tuple[bool, float, float, int]:
        if not self._edge_noise_guard:
            return False, 0.0, 0.0, 0
        flat, zcr, n = self._edge_noise_metrics(audio_s16)
        if n < 3:
            return False, flat, zcr, n
        return (flat >= 0.25 and zcr >= 0.20), flat, zcr, n

    @staticmethod
    def _edge_modulated_voice(audio_s16: np.ndarray) -> bool:
        # Only inspect audio already flagged by the original broadband guard.
        # A median over a whole phrase can hide vowels in long noisy pauses.
        if len(audio_s16) < 8000:
            return False
        x = audio_s16[-128000:].astype(np.float32) / 32768.0
        frames = np.lib.stride_tricks.sliding_window_view(x, 512)[::256]
        centered = frames - frames.mean(axis=1, keepdims=True)
        power = np.mean(centered * centered, axis=1)
        active = power[power >= 1e-5]
        if active.size < 24:
            return False
        floor = np.percentile(active, 15)
        # Compute features on energetic frames only. Keep original time indices.
        idx = np.flatnonzero(power > floor * 1.6)
        if idx.size < 8:
            return False
        v = centered[idx]
        spec = np.abs(np.fft.rfft(v * np.hanning(512), axis=1)) ** 2 + 1e-20
        flat = np.exp(np.mean(np.log(spec), axis=1)) / np.mean(spec, axis=1)
        ac = np.fft.irfft(np.abs(np.fft.rfft(v, n=1024, axis=1)) ** 2, axis=1)
        lags = ac[:, 40:215] / ac[:, :1]
        good = (flat < 0.24) & (lags.max(axis=1) > 0.30)
        if np.count_nonzero(good) < 8:
            return False
        # Require local persistence and distinguish a fixed tone from changing pitch.
        # A phone alert can have a varying fundamental. Require energy at
        # several distinct frequencies at once, on more than an isolated frame.
        bins = spec[good]
        peaks = (bins[:, 1:-1] > bins[:, :-2]) & (bins[:, 1:-1] > bins[:, 2:])
        peaks &= bins[:, 1:-1] > (np.median(bins, axis=1, keepdims=True) * 24.0)
        rich = np.count_nonzero(peaks, axis=1) >= 3
        if np.count_nonzero(rich) < max(4, len(bins) // 5):
            return False
        # A stationary chime can have three strong harmonics. If the same
        # frequency band dominates almost all frames, preserve the noise veto.
        dominant = bins.argmax(axis=1)
        if np.mean(np.abs(dominant - np.median(dominant)) <= 1) >= 0.97:
            return False
        pitch = lags[good].argmax(axis=1)
        mask = np.zeros(len(frames), dtype=np.int32)
        mask[idx[good]] = 1
        return bool(np.ptp(pitch) >= 4 and np.max(np.convolve(mask, np.ones(12), 'valid')) >= 6)

    def _edge_input_noise(self, audio_s16: np.ndarray) -> Tuple[bool, float, float, int]:
        hit, flat, zcr, n = self._edge_is_noise_like(audio_s16)
        if hit and os.environ.get("EDGE_MODULATED_VOICE") == "1":
            if self._edge_modulated_voice(audio_s16):
                return False, flat, zcr, n
        return hit, flat, zcr, n

    async def _edge_prebuffer_pcm(self, pcm_gen: Any, sr: int, timing: Dict[str, Any]):
        """Hold the first clause's PCM under an adaptive jitter reserve.

        Legacy mode (EDGE_TTS_JITTER_TARGET_MS=0) is unchanged: release once
        EDGE_TTS_PREBUFFER_MS is buffered.  Adaptive mode releases once
        buffered_ms + waited_ms >= target, bounding both TTFA inflation on
        short first yields and underruns from ~160-170 ms worker cadence.
        """
        if self._edge_tts_jitter_target_ms <= 0.0:
            need = int(self._edge_tts_prebuffer_ms / 1000.0 * sr) * 2
            buf = bytearray()
            try:
                async for pcm in pcm_gen:
                    if not pcm:
                        continue
                    if not buf:
                        timing["prebuffer_start_ts"] = time.perf_counter()
                    buf.extend(pcm)
                    if len(buf) >= need:
                        yield bytes(buf)
                        buf.clear()
                        break
                if buf:
                    yield bytes(buf)
                    buf.clear()
                async for pcm in pcm_gen:
                    yield pcm
            finally:
                await pcm_gen.aclose()
            return
        target_ms = self._edge_tts_jitter_target_ms
        buf = bytearray()
        first_ts: Optional[float] = None
        aiter = pcm_gen.__aiter__()
        pending: Optional[asyncio.Task[Any]] = None

        async def _next_pcm() -> Optional[bytes]:
            nonlocal pending
            while True:
                if pending is None:
                    pending = asyncio.create_task(aiter.__anext__())
                done, _ = await asyncio.wait(
                    [pending],
                    timeout=(
                        max(
                            0.0,
                            first_ts
                            + max(
                                0.0,
                                target_ms
                                - len(buf) * 500.0 / max(1, sr),
                            )
                            / 1000.0
                            - time.perf_counter(),
                        )
                        if (buf and first_ts is not None)
                        else None
                    ),
                )
                if pending not in done:
                    if (time.perf_counter() - (first_ts or 0.0)) * 1000.0 + len(
                        buf
                    ) * 500.0 / max(1, sr) >= target_ms - 1e-9:
                        return None
                    continue
                try:
                    pcm = pending.result()
                except StopAsyncIteration:
                    pending = None
                    return b""
                pending = None
                if pcm:
                    return pcm

        try:
            while True:
                pcm = await _next_pcm()
                if pcm is None:
                    break
                if pcm == b"":
                    break
                if not buf:
                    first_ts = time.perf_counter()
                    timing["prebuffer_start_ts"] = first_ts
                buf.extend(pcm)
                if (
                    (time.perf_counter() - (first_ts or 0.0)) * 1000.0
                    + len(buf) * 500.0 / max(1, sr)
                    >= target_ms - 1e-9
                ):
                    yield bytes(buf)
                    buf.clear()
                    break
            if buf:
                yield bytes(buf)
                buf.clear()
            if pending is not None:
                try:
                    pcm = await pending
                except StopAsyncIteration:
                    pcm = b""
                pending = None
                if pcm:
                    yield pcm
            async for pcm in aiter:
                if pcm:
                    yield pcm
        finally:
            if pending is not None:
                pending.cancel()
                try:
                    await pending
                except BaseException:
                    pass
            await pcm_gen.aclose()

    def _launch_spec(self) -> None:
        if not self._speech_buf:
            return
        audio_s16 = np.concatenate(self._speech_buf)
        if len(audio_s16) < 3200:
            return
        if self._edge_noise_guard and self._spec_task is None:
            if self._edge_noise_latched:
                return
            hit, flat, zcr, n = self._edge_input_noise(audio_s16)
            if hit:
                self._edge_noise_latched = True
                if self._trace:
                    self._trc(
                        "edge_noise_guard_skip_spec",
                        flat=round(flat, 3),
                        zcr=round(zcr, 3),
                        active=n,
                    )
                return
        if self._spec_task is None:
            if self._asr_inflight > 0:
                return
            self._spec_noise_ok = self._edge_noise_guard
            self._spec_asr_buf_frames = len(self._speech_buf)
            self._spec_asr_peak_rms = self._utt_peak_rms
            if self._trace:
                self._trc(
                    "spec_launch",
                    samples=len(audio_s16),
                    silence_frames=self._silence_frames,
                )
            self._reset_text_endpoint()
            self._spec_task = asyncio.create_task(self._spec_asr(audio_s16, self._prefix_task))
            self._spec_asr_epoch = self.epoch
            watcher = asyncio.create_task(self._watch_spec_asr(self._spec_task))
            self._bg_tasks.add(watcher)
            watcher.add_done_callback(self._bg_tasks.discard)
        if self.early_turn and self._endpoint_task is None:
            self._endpoint_task = asyncio.create_task(
                self._predict_endpoint(audio_s16.astype(np.float32) / 32768.0)
            )

    async def _watch_spec_asr(self, task: "asyncio.Task[Any]") -> None:
        """React immediately when provisional ASR completes instead of waiting up to 16 ms."""
        try:
            await task
        except (asyncio.CancelledError, Exception):
            return
        if task is not self._spec_task or not self._in_speech:
            return
        if self._resume_speech_frames > 0:
            return
        # Guard against overhang pre-launch if louder speech arrived after snapshot.
        extra_frames = len(self._speech_buf) - self._spec_asr_buf_frames
        if extra_frames > 0 and self._utt_peak_rms > self._spec_asr_peak_rms * 1.15 and extra_frames > 3:
            self._spec_task = None
            self._spec_noise_ok = False
            self._launch_spec()
            return
        if not self._text_endpoint:
            self._maybe_start_spec_turn()
            return
        ep_cls, ep_frames = self._text_endpoint_poll()
        if ep_cls is not None and self._silence_frames >= ep_frames:
            # Start SpecTurn first so the adopted S3 path stays uniform, yield
            # one tick for _spec_llm_loop to fire its POST, then finalize.
            self._maybe_start_spec_turn()
            await asyncio.sleep(0)
            if task is self._spec_task and self._in_speech and self._resume_speech_frames == 0:
                await self._finalize_user_turn(
                    trigger=f"text_{ep_cls}(sil={self._silence_frames})"
                )
            return
        self._maybe_start_spec_turn()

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
        # A provisional match has NO effects. Re-evaluate the final ASR below.
        route = getattr(self, "_no_tool", None)
        barge = getattr(self, "_barge_route", None)
        if barge and self._cut_epoch == self.epoch and barge(provisional_text):
            return
        if route and route(provisional_text):
            return
        calc = getattr(self, "_calc", None)
        if calc and calc(provisional_text):
            return
        norm = _norm_text(provisional_text)
        if not provisional_text or not norm or len(norm) < 2:
            return
        # Protect multi-turn LLM KV cache from mid-sentence pauses and plosive
        # closures (e.g. 2-4 char fragments like "夏天"/"谢谢你", or neutral/open
        # mid-utterance pauses like q07 "夏天吃什么水果" before "比较好？").
        if self._text_endpoint:
            ep_cls, ep_frames = self._text_endpoint_poll()
            if ep_cls == "open" and self._silence_frames < max(28, ep_frames - 16):
                return
            if ep_cls == "neutral":
                min_sil = 28 if len(norm) <= 4 else min(12, ep_frames)
                if self._silence_frames < min_sil:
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
        spec.kv_request = self._kv_request()
        payload = {
            "messages": _request_view(spec.shadow_history),
            **spec.kv_request,
            "max_tokens": 256,
            "temperature": self._gw_llm_temperature,
            "top_k": self._gw_llm_top_k,
            "top_p": self._gw_llm_top_p,
            "repetition_penalty": self._gw_llm_repetition_penalty,
            "enable_thinking": False,
            "stream": True,
        }
        spec.llm_active = True
        self._spec_llm_done = False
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
                        if self._use_kv and not isinstance(spec.llm_usage, dict):
                            raise RuntimeError("LLM stream ended before KV usage")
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
                                if (self._llm_lookahead and spec.live
                                        and new_clauses and spec.llm_active):
                                    self._pause_llm()
                                elif (self._llm_pace_tokens_per_chunk > 0
                                      and spec.live and spec.llm_active
                                      and self._llm_pace_budget > 0):
                                    self._llm_pace_budget -= 1
                                    if self._llm_pace_budget <= 0 or not spec.clause_q.empty():
                                        self._pause_llm()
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
                                if (self._llm_lookahead and spec.live
                                        and new_clauses and spec.llm_active):
                                    self._pause_llm()
                                elif (self._llm_pace_tokens_per_chunk > 0
                                      and spec.live and spec.llm_active
                                      and self._llm_pace_budget > 0):
                                    self._llm_pace_budget -= 1
                                    if self._llm_pace_budget <= 0 or not spec.clause_q.empty():
                                        self._pause_llm()
                    if "usage" in data:
                        spec.llm_usage = data["usage"]
                else:
                    # A clean EOF may follow a server abort. Do not publish
                    # the incomplete answer as a committed conversation turn.
                    raise RuntimeError("LLM stream ended before [DONE]")
            if not self._spec_alive(spec):
                return
            rem = spec.splitter.flush()
            if rem:
                spec.clause_q.put_nowait(rem)
            spec.clause_q.put_nowait(None)
            spec.llm_active = False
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
            spec.llm_active = False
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
        finally:
            spec.llm_active = False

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
                # Gate on the serial single-request TTS worker: never open a
                # new socket while a previous (e.g. slow-cancelled) request is
                # still in flight.
                await self._wait_tts_idle()
                if not self._spec_alive(spec):
                    return
                held = False
                lookahead = bool(self._llm_lookahead and self.llm_stop_path)
                keepalive_task: Optional[asyncio.Task[Any]] = None
                if lookahead:
                    # First chunk of the clause stays protected from LLM
                    # contention; afterwards the LLM is allowed to run only
                    # until the next clause is queued (see _spec_llm_loop).
                    if spec.llm_active:
                        self._pause_llm()
                    elif self._llm_paused:
                        self._resume_llm()
                    if spec.live or spec.llm_active:
                        keepalive_task = asyncio.create_task(
                            self._llm_watchdog_keepalive()
                        )
                elif self._llm_stop_hold_clause and self.llm_stop_path:
                    held = self._pause_llm() or self._llm_paused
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
                    spec_robust_mode = (
                        os.environ.get("TTS_ROBUST_STREAM", "0") == "1"
                    )
                    spec_clause_meta: Dict[str, Any] = hint42.Meta()
                    if self.tts_stream_addr:
                        sr = self.tts_stream_sr
                        pcm_gen = self._tts_stream_clause(
                            clause,
                            spec.epoch,
                            clause_idx,
                            meta=spec_clause_meta if spec_robust_mode else None,
                            owner=spec,
                            first_audio=(clause_idx == 0 and spec.first_pcm_ts is None),
                        )
                        try:
                            async for pcm in pcm_gen:
                                if not self._spec_alive(spec):
                                    return
                                is_first = first_ms is None
                                if is_first:
                                    now_pcm = time.perf_counter()
                                    first_ms = (now_pcm - t_tts0) * 1000.0
                                    if spec.first_pcm_ts is None:
                                        spec.first_pcm_ts = now_pcm
                                        spec.tts_first_ms = round(first_ms, 2)
                                        spec.first_pcm_text = clause
                                audio_parts.append(pcm)
                                # Give TTS a head start, then let the LLM prepare
                                # the following phrase before the current one ends.
                                if lookahead:
                                    if (spec.live and self._llm_paused
                                            and spec.clause_q.empty()):
                                        self._resume_llm()
                                elif (self._llm_pace_tokens_per_chunk > 0
                                      and spec.live and held and self._llm_paused
                                      and spec.llm_active and spec.clause_q.empty()
                                      and len(pcm) >= 7680
                                      and self._playout_est.lead_ms(time.perf_counter()) >= 220.0):
                                    # Cooperative 1-token pulse during steady 240 ms chunks:
                                    # +27.5 ms on top of 173 ms TTS keeps RTF < 0.85 while
                                    # filling clause 1 ahead of clause 0 draining.
                                    self._llm_pace_budget = self._llm_pace_tokens_per_chunk
                                    self._resume_llm()
                                elif (held and self._resume_audio_ms and self._llm_paused
                                        and sum(map(len, audio_parts)) * 500 >= sr * self._resume_audio_ms):
                                    self._resume_llm()
                                    held = False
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
                        if first_ms is None and not (
                            spec_robust_mode and spec_clause_meta.get("failed")
                        ):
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
                            audio_bytes = tts_resp.content
                            audio_parts = [audio_bytes]
                            if audio_bytes:
                                if spec.first_pcm_ts is None:
                                    spec.first_pcm_ts = time.perf_counter()
                                    spec.tts_first_ms = round(tts_ms, 2)
                                    spec.first_pcm_text = clause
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
                    spec_clause_extra: Dict[str, Any] = {}
                    if spec_robust_mode:
                        spec_failed = bool(spec_clause_meta.get("failed"))
                        spec_speech_ms = self._tts_pcm_active_ms(
                            audio_bytes,
                            sr,
                            float(os.environ.get("TTS_TRIM_THRESHOLD", "0.010")),
                        )
                        spec_clause_extra = {
                            **hint42.fields(spec_clause_meta),
                            "failed": spec_failed,
                            "speech_ms": round(spec_speech_ms, 1),
                            "attempts": int(spec_clause_meta.get("attempts") or 0),
                            "tail_cut": bool(spec_clause_meta.get("tail_cut")),
                        }
                        if spec_clause_meta.get("tail_pad_ms"):
                            spec_clause_extra["tail_pad_ms"] = spec_clause_meta["tail_pad_ms"]
                        if spec_clause_extra["tail_cut"] and spec_clause_meta.get("error"):
                            spec_clause_extra["error"] = spec_clause_meta["error"]
                        if spec_failed:
                            spec_clause_extra["error"] = (
                                spec_clause_meta.get("error") or "no_speech_onset"
                            )
                    done_ev = (
                        "clause_done",
                        clause_idx,
                        clause,
                        round(tts_ms, 2),
                        sr,
                        round(len(audio_bytes) / 2.0 / sr * 1000.0, 1),
                        round(first_ms, 2) if first_ms is not None else None,
                        spec_clause_extra,
                        spec_clause_meta.pending,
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
                    if lookahead:
                        if not spec.live:
                            # Speculation has no playback yet: keep the shadow
                            # LLM moving so the next clause is ready on adopt.
                            self._resume_llm()
                        elif self._llm_paused and spec.clause_q.empty():
                            self._resume_llm()
                    elif held:
                        self._llm_pace_budget = 0
                        keep_paused = bool(
                            self._llm_stop_hold_clause
                            and spec.live
                            and spec.epoch == self.epoch
                            and not spec.clause_q.empty()
                        )
                        if not keep_paused:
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
        # Never adopt a model stream for a local command, even if punctuation
        # is the only difference and both normalized hashes are identical.
        route = getattr(self, "_no_tool", None)
        if route and route(user_text):
            return False, "local_no_tool"
        calc = getattr(self, "_calc", None)
        if calc and calc(user_text):
            return False, "local_calculation"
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
        spec.adopted_epoch = epoch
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
        self._playout_est.reset()
        metrics.update(self._spec_metric_fields(spec, True, t_turn_end))
        # Adoption already required exact user text. Keep the trimmed prompt
        # private until the entire turn succeeds, including live SSE and TTS.
        pending_history = spec.shadow_history
        pending_hints = []
        committed = False
        speaking_sent = False
        if spec.first_clause_ready_ts is not None:
            self._set_state_nowait("speaking")
            speaking_sent = True

        edge_prebuf_buf = bytearray()
        edge_prebuf_idx = -1
        edge_prebuf_sr = 0
        edge_prebuf_ts = None
        edge_prebuf_active = (
            self._edge_tts_prebuffer_ms > 0.0
            or self._edge_tts_jitter_target_ms > 0.0
        )
        edge_prebuf_jitter = self._edge_tts_jitter_target_ms > 0.0
        edge_prebuf_need = max(
            1,
            int(self._edge_tts_prebuffer_ms / 1000.0 * max(1, self.tts_stream_sr)) * 2,
        )
        try:
            guard_chunk_ms = max(
                0.0,
                float(os.environ.get("TTS_UNDERRUN_GUARD_CHUNK_MS", "0") or "0"),
            )
            guard_lead_ms = max(
                0.0,
                float(os.environ.get("TTS_UNDERRUN_GUARD_LEAD_MS", "25") or "25"),
            )
            guard_max_ms = max(
                0.0,
                float(os.environ.get("TTS_UNDERRUN_GUARD_MAX_MS", "1500") or "1500"),
            )
        except Exception:
            guard_chunk_ms = 0.0
            guard_lead_ms = 25.0
            guard_max_ms = 1500.0
        guard_enabled = guard_chunk_ms > 0.0
        guard_sent_ms = 0.0
        last_pcm_idx = 0
        last_pcm_sr = int(getattr(self, "tts_stream_sr", 24000) or 24000)
        last_sent_sample = 0
        fade_samples = self._tts_boundary_fade_samples

        def edge_prebuf_ready(now: Optional[float] = None) -> bool:
            if not edge_prebuf_buf:
                return True
            if edge_prebuf_jitter:
                cur = time.perf_counter() if now is None else now
                buf_ms = len(edge_prebuf_buf) * 500.0 / max(1, edge_prebuf_sr)
                waited_ms = (
                    (cur - edge_prebuf_ts) * 1000.0
                    if edge_prebuf_ts is not None
                    else 0.0
                )
                return (
                    waited_ms + buf_ms
                    >= self._edge_tts_jitter_target_ms - 1e-9
                )
            return len(edge_prebuf_buf) >= edge_prebuf_need

        def edge_prebuf_timeout() -> Optional[float]:
            if (
                not edge_prebuf_buf
                or not edge_prebuf_jitter
                or edge_prebuf_ts is None
                or metrics["ttfa_ms"] is not None
            ):
                return None
            now = time.perf_counter()
            if edge_prebuf_ready(now):
                return 0.0
            buf_ms = len(edge_prebuf_buf) * 500.0 / max(1, edge_prebuf_sr)
            deadline = edge_prebuf_ts + max(
                0.0, self._edge_tts_jitter_target_ms - buf_ms
            ) / 1000.0
            return max(0.0, deadline - now)

        guard_padded = False

        async def emit_pcm_now(
            pcm: bytes, clause_idx: int, sr: int, *, is_guard: bool = False
        ) -> None:
            nonlocal speaking_sent, last_pcm_idx, last_pcm_sr, last_sent_sample, guard_padded
            even = (len(pcm) & ~1) if pcm else 0
            if even < 2:
                return
            if even != len(pcm):
                pcm = pcm[:even]
            last_pcm_idx, last_pcm_sr = clause_idx, sr
            if is_guard:
                guard_padded = True
            elif guard_padded:
                if fade_samples > 0:
                    pcm = self._pcm_fade_in(pcm, fade_samples)
                guard_padded = False
            if pcm and len(pcm) >= 2:
                last_sent_sample = struct.unpack_from("<h", pcm, len(pcm) - 2)[0]
            if not speaking_sent:
                self._set_state_nowait("speaking")
                speaking_sent = True
            first_pcm = metrics["ttfa_ms"] is None
            if first_pcm:
                now_pcm = time.perf_counter()
                if metrics["llm_ttft_ms"] is None and spec.llm_ttft_ms is not None:
                    metrics["llm_ttft_ms"] = spec.llm_ttft_ms
                tts_first = spec.tts_first_ms
                if tts_first is None:
                    base_ts = spec.tts_start0_ts or now_pcm
                    tts_first = round((now_pcm - base_ts) * 1000.0, 2)
                metrics["tts_first_ms"] = round(float(tts_first), 2)
                # Only post-adoption waiting can delay playback for the user.
                wait_base = max(edge_prebuf_ts, spec.adopted_ts or edge_prebuf_ts) if edge_prebuf_ts is not None else now_pcm
                metrics["tts_prebuffer_ms"] = (
                    round(max(0.0, (now_pcm - wait_base) * 1000.0), 2)
                    if edge_prebuf_ts is not None else 0.0
                )
                ready_ts = spec.first_clause_ready_ts or now_pcm
                raw_ready_ms = round((ready_ts - t_turn_end) * 1000.0, 2)
                metrics["first_clause_ready_ms"] = max(0.0, raw_ready_ms)
                metrics["spec_first_clause_ready_raw_ms"] = raw_ready_ms
                metrics["spec_first_clause_lead_ms"] = round(
                    max(0.0, (t_turn_end - ready_ts) * 1000.0), 2
                )
                metrics["ttfa_ms"] = round((now_pcm - t_turn_end) * 1000.0, 2)
            if await self.send_audio(pcm, sr, epoch, clause_idx) is False:
                raise ConnectionError("audio write failed")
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
                        (spec.first_pcm_text or "")[:16],
                        metrics.get("spec_lead_ms") or 0.0,
                    ),
                    flush=True,
                )

        async def flush_prebuffer() -> None:
            if not edge_prebuf_buf:
                return
            out = bytes(edge_prebuf_buf)
            edge_prebuf_buf.clear()
            if epoch == self.epoch:
                await emit_pcm_now(out, edge_prebuf_idx, edge_prebuf_sr)

        async def emit_pcm(pcm: bytes, clause_idx: int, sr: int) -> None:
            nonlocal edge_prebuf_idx, edge_prebuf_sr, edge_prebuf_ts
            if not pcm:
                return
            if edge_prebuf_buf and (edge_prebuf_idx, edge_prebuf_sr) != (clause_idx, sr):
                await flush_prebuffer()
            if epoch != self.epoch:
                return
            # A failed clause without onset doesn't count as the first audio.
            if edge_prebuf_active and metrics["ttfa_ms"] is None:
                if not edge_prebuf_buf:
                    edge_prebuf_ts = (
                        spec.first_pcm_ts
                        if (clause_idx == 0 and spec.first_pcm_ts is not None)
                        else time.perf_counter()
                    )
                edge_prebuf_idx, edge_prebuf_sr = clause_idx, sr
                edge_prebuf_buf.extend(pcm)
                if edge_prebuf_ready():
                    await flush_prebuffer()
                return
            await emit_pcm_now(pcm, clause_idx, sr)

        async def emit_clause_done(ev: Tuple[Any, ...]) -> None:
            # Short clauses cannot reach the threshold after their stream ends.
            if edge_prebuf_buf and ev[1] == edge_prebuf_idx:
                await flush_prebuffer()
            if epoch != self.epoch:
                return
            if len(ev) >= 8:
                (
                    _,
                    clause_idx,
                    clause,
                    tts_ms,
                    sr,
                    audio_ms,
                    _,
                    clause_extra,
                ) = ev[:8]
            else:
                _, clause_idx, clause, tts_ms, sr, audio_ms, _ = ev
                clause_extra = {}
            payload = {
                "type": "tts_clause",
                "epoch": epoch,
                "clause_idx": clause_idx,
                "text": clause,
                "tts_ms": tts_ms,
                "sample_rate": sr,
                "audio_ms": audio_ms,
            }
            if clause_extra:
                payload.update(clause_extra)
                if clause_extra.get("failed"):
                    metrics["tts_failed_clauses"] = (
                        int(metrics.get("tts_failed_clauses") or 0) + 1
                    )
                if clause_extra.get("tail_cut"):
                    metrics["tts_tail_cuts_clauses"] = (
                        int(metrics.get("tts_tail_cuts_clauses") or 0) + 1
                    )
            await self.send_json(payload)
            if len(ev) > 8:
                hint42.stage(pending_hints, ev[8])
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
                self._refresh_llm_watchdog()
                while True:
                    wait_s = edge_prebuf_timeout()
                    guard_due = False
                    if (
                        guard_enabled
                        and metrics["ttfa_ms"] is not None
                        and not tts_done
                        and guard_sent_ms < guard_max_ms
                        and epoch == self.epoch
                    ):
                        lead_now_ms = self._playout_est.lead_ms(
                            time.perf_counter()
                        )
                        guard_wait = max(
                            0.0,(lead_now_ms - guard_lead_ms) / 1000.0
                        )
                        if wait_s is None or guard_wait < wait_s:
                            wait_s = guard_wait
                            guard_due = True
                    if wait_s is None:
                        ev = await spec.out_q.get()
                        break
                    if wait_s <= 0.0:
                        if guard_due:
                            if not spec.out_q.empty():
                                ev = spec.out_q.get_nowait()
                                break
                            nbytes = max(
                                2,
                                int(last_pcm_sr * guard_chunk_ms / 1000.0) * 2,
                            )
                            gpkt = (
                                self._pcm_ramp_from_sample(last_sent_sample, nbytes, fade_samples)
                                if fade_samples > 0 and last_sent_sample != 0
                                else b"\x00" * nbytes
                            )
                            await emit_pcm_now(gpkt, last_pcm_idx, last_pcm_sr, is_guard=True)
                            guard_sent_ms += guard_chunk_ms
                            continue
                        await flush_prebuffer()
                        continue
                    try:
                        ev = await asyncio.wait_for(spec.out_q.get(), timeout=wait_s)
                        break
                    except asyncio.TimeoutError:
                        if guard_due:
                            nbytes = max(
                                2,
                                int(last_pcm_sr * guard_chunk_ms / 1000.0) * 2,
                            )
                            gpkt = (
                                self._pcm_ramp_from_sample(last_sent_sample, nbytes, fade_samples)
                                if fade_samples > 0 and last_sent_sample != 0
                                else b"\x00" * nbytes
                            )
                            await emit_pcm_now(gpkt, last_pcm_idx, last_pcm_sr, is_guard=True)
                            guard_sent_ms += guard_chunk_ms
                        else:
                            await flush_prebuffer()
                        continue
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
            await flush_prebuffer()
            if guard_sent_ms > 0.0:
                metrics["underrun_guard_ms"] = round(guard_sent_ms, 1)
            if full_reply and epoch == self.epoch:
                # Only a completed LLM turn may retain a user with an audio notice.
                retain_user = False
                if os.environ.get("TTS_COMPLETION_V1") == "1" and (
                    metrics.get("tts_failed_clauses") or metrics.get("tts_tail_cuts_clauses")
                    or (getattr(self, "tts_stream_addr", None) and not metrics["clauses"])
                ):
                    if os.environ.get("TTS_HISTORY_AUDIO_NOTICE") == "1":
                        if (not llm_done or not user_text.strip() or not pending_history
                                or pending_history[-1] != {"role": "user", "content": user_text}
                                or not self._audio_history_current(epoch, spec.kv_request, spec)):
                            return
                        retain_user = True
                        metrics["history_status"] = "user_with_audio_notice"
                    else:
                        metrics["history_uncommitted"] = True
                await self.send_json(
                    {
                        "type": "llm_final",
                        "epoch": epoch,
                        "text": full_reply,
                        "metrics": metrics,
                    }
                )
                if retain_user:
                    # Cancellation, reset, a new turn or a failed send must not
                    # publish a stale user message. No await across the commit.
                    if not self._audio_history_current(epoch, spec.kv_request, spec):
                        return
                    self._record_audio_notice(pending_history, spec.kv_request)
                elif not metrics.get("history_uncommitted"):
                    if (os.environ.get("TTS_HISTORY_AUDIO_NOTICE") == "1"
                            and not self._audio_history_current(epoch, spec.kv_request, spec)):
                        return
                    self.history = self._trim_history_copy(
                        [*pending_history, {"role": "assistant", "content": full_reply}]
                    )
                    committed = True
                    hint42.publish(self, pending_hints, epoch)
            if epoch == self.epoch:
                await self._set_state("idle")
            self._emit_metrics_jsonl(metrics)
        finally:
            if not committed:
                self._abort_kv_request(spec.kv_request)
            if self._spec_turn is spec:
                if (not committed and os.environ.get("TTS_COMPLETION_V1") == "1"
                        and os.environ.get("TTS_HISTORY_AUDIO_NOTICE") == "1"
                        and spec.tts_task is not None and not spec.tts_task.done()):
                    # A live LLM failure may leave the consumer without an end
                    # marker. On older asyncio, cancellation racing a completed
                    # wait_for can be lost. Stop new clauses and wake the queue.
                    spec.state = SPEC_S4_DISCARDING
                    spec.clause_q.put_nowait(None)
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

    @staticmethod
    def _barge_features(pcm: np.ndarray) -> Dict[str, Any]:
        """Descriptive features only. Input is 16 kHz mono, at most 32 VAD hops."""
        flat, zcr, active = VoiceSession._edge_noise_metrics(pcm)
        result = dict(active_windows=active)
        if active < 3:
            return result
        # Match the 32 ms windows, 16 ms stride and silence mask of _edge_noise_metrics.
        frames = np.lib.stride_tricks.sliding_window_view(pcm, 512)[::256].astype(float)
        rms = np.sqrt(np.mean(frames ** 2, axis=1)) / 32768.0
        voiced = rms >= 10 ** (-50 / 20)
        x = frames[voiced]
        x -= x.mean(axis=1, keepdims=True)
        # Peak normalized autocorrelation over 80-400 Hz pitch candidates.
        # Zero padding avoids circular wrap. Normalize both overlapping slices.
        lag = np.arange(40, 201)
        power = np.abs(np.fft.rfft(x, n=1024, axis=1)) ** 2
        ac = np.fft.irfft(power, n=1024, axis=1)[:, lag]
        energy = np.cumsum(x * x, axis=1)
        left = energy[:, 511 - lag]
        right = energy[:, -1:] - energy[:, lag - 1]
        peaks = np.max(ac / np.sqrt(np.maximum(left * right, 1e-12)), axis=1)
        # Change in spectral shape, independent of overall gain.
        mag = np.abs(np.fft.rfft(x * np.hanning(512), axis=1))
        mag /= np.maximum(np.linalg.norm(mag, axis=1, keepdims=True), 1e-12)
        pairs = np.diff(np.flatnonzero(voiced)) == 1
        flux = np.linalg.norm(np.diff(mag, axis=0), axis=1)[pairs]
        lo, hi = np.percentile(rms[voiced], (10, 90))
        result.update(flat=round(flat, 5), zcr=round(zcr, 5),
                      periodicity=round(float(np.median(peaks)), 5),
                      flux=round(float(np.median(flux)), 5) if flux.size else None,
                      envelope_db=round(float(20 * np.log10(hi / lo)), 3))
        return result

    def _log_barge_candidate(self, decision: str, prob=None, intent=False) -> None:
        # Snapshot before any buffer reset. No extra ASR, network or disk work.
        # Best effort, at most one background measurement per session at a time.
        if not getattr(self, "_barge_log_id", None) or self.state not in ("speaking", "thinking"):
            return
        if self._speech_frames < self.vad_onset_frames:
            return
        if self._barge_log_task is not None and not self._barge_log_task.done():
            return
        probe = self._barge_probe
        status = ("disabled" if not self._probe_barge else "absent" if probe is None else
                  "cancelled" if probe.cancelled() else "ready" if probe.done() else "pending")
        count = min(self._speech_frames, 32)
        pcm = np.concatenate(self._speech_buf[-count:])
        row = dict(session=self._barge_log_id, time_ms=time.time_ns() // 1000000,
                   epoch_before=self.epoch, state=self.state, decision=decision,
                   frames=self._speech_frames, measured_frames=count,
                   normal_frames=max(self.vad_onset_frames, self._barge_min_frames),
                   cut_prob=round(float(prob), 4) if prob is not None else None,
                   probe=status, intent_match=intent if status == "ready" else None)

        def emit():
            start = time.perf_counter()
            try:
                row.update(VoiceSession._barge_features(pcm))
            except Exception as exc:
                row["measurement_error"] = type(exc).__name__
            row["compute_ms"] = round((time.perf_counter() - start) * 1000, 3)
            try:
                print("[barge-acoustic] " + json.dumps(row, allow_nan=False), flush=True)
            except (OSError, ValueError):
                pass

        task = asyncio.create_task(asyncio.to_thread(emit))
        self._barge_log_task = task
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    def _clear_barge_probe(self) -> None:
        task, self._barge_probe = self._barge_probe, None
        if task is not None and not task.done():
            task.cancel()

    def _confirmed_barge(self) -> bool:
        # A partial transcript is an onset hint only. Never commit it to history
        # or submit it as the final text. Sustained speech bypasses this hint.
        if self._speech_frames == 11 and not self._barge_probe:
            audio = np.concatenate(self._speech_buf[-15:])
            if not self._edge_is_noise_like(audio)[0]:
                task = asyncio.create_task(self._spec_asr(audio))
                self._barge_probe = task
                self._bg_tasks.add(task)
                task.add_done_callback(self._bg_tasks.discard)
        task = self._barge_probe
        if task is None or not task.done() or task.cancelled():
            if getattr(self, "_barge_semantic_log", False):
                self._log_barge_hint(task, None)
            return False
        text = (task.result() or {}).get("text") or ""
        matched = bool(re.match(r"^(?:请|先|快|马上|你先|哎|喂|麻烦你)*"
                             r"(?:停|取消|暂停|等等|等一下|等会|换|别|不对|不要|打住|错了|重来|重新)",
                             text.strip()))
        if getattr(self, "_barge_semantic_log", False):
            self._log_barge_hint(task, matched)
        return matched

    def _log_barge_hint(self, task, matched: Optional[bool]) -> None:
        # Observe the first eligible frame, before the probability gate. No extra
        # inference, transcript logging, waits or changes to the cut decision.
        n = self._speech_frames
        if n == 1:
            self._hint_logged = False
        normal = max(self.vad_onset_frames, self._barge_min_frames)
        if n < (self.vad_onset_frames if matched else normal) or getattr(self, "_hint_logged", False):
            return
        self._hint_logged = True
        try:
            status = ("absent" if task is None else "cancelled" if task.cancelled() else
                      "pending" if not task.done() else "failed" if task.result() is None else "ready")
            result = task.result() if status == "ready" else {}
            text = (result.get("text") or "").strip()
            tier = self._text_endpoint_decision(text)[0] if text else None
            row = dict(time_ms=time.time_ns() // 1000000, session=getattr(self, "_barge_log_id", None),
                       epoch_before=self.epoch, state=self.state, frames=n, normal_frames=normal,
                       probe=status, chars=len(_norm_text(text)) if status == "ready" else None,
                       intent_match=matched if status == "ready" else None, endpoint_tier=tier,
                       asr_wall_ms=result.get("spec_asr_wall_ms"))
        except Exception:
            return

        def emit():
            try:
                print("[barge-semantic] " + json.dumps(row, allow_nan=False), flush=True)
            except (OSError, ValueError, TypeError):
                pass

        asyncio.get_running_loop().call_soon(emit)

    def _reset_vad_buffers(self) -> None:
        self._cut_epoch = None
        self._clear_barge_probe()
        self._discard_prefix()
        self._speech_buf.clear()
        self._in_speech = False
        self._speech_frames = 0
        self._silence_frames = 0
        self._buf_total_frames = 0
        self._edge_noise_latched = False
        self._utt_peak_rms = 0.0
        self._resume_speech_frames = 0
        self._quiet_tail_frames = 0
        self._spec_noise_ok = False
        self._spec_asr_buf_frames = 0
        self._spec_asr_peak_rms = 0.0
        self._reset_text_endpoint()

    async def handle_pcm_chunk(self, pcm_bytes: bytes) -> None:
        """Ingest raw 16kHz s16le mono PCM bytes from browser/client."""
        if not pcm_bytes:
            return
        if os.environ.get("EDGE_PCM_ALIGN", "0") == "1":
            data = self._pcm_byte_tail + pcm_bytes
            even = len(data) & ~1
            self._pcm_byte_tail = data[even:]
            if even == 0:
                # Keep the single odd byte buffered until the next chunk.
                self._last_chunk_ts = time.perf_counter()
                return
            chunk = np.frombuffer(data[:even], dtype=np.int16)
        else:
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
        if self._is_assistant_echo(frame_s16):
            if not self._in_speech:
                # Drop echo frames that slipped into barge-detection speech
                # accumulation so they cannot complete an onset or leak into
                # the next user utterance buffer.
                self._log_barge_candidate("echo_reset", intent=None)
                self._clear_barge_probe()
                self._speech_frames = 0
                self._speech_buf.clear()
                self._buf_total_frames = 0
            if self._trace:
                self._trc("barge_echo_suppressed")
            return
        prob, is_speech = self.td.process_vad_frame(frame_s16)
        barge_active = self.state in ("thinking", "speaking")
        frame_rms = float(
            np.sqrt(np.mean(frame_s16.astype(np.float32) ** 2)) * (1.0 / 32768.0)
        )
        # Apply dither floor only outside barge-in so interrupt frame counts
        # (e.g. b_haode=28 vs VAD_BARGE_MIN_FRAMES=29) remain identical.
        if not barge_active and self._vad_energy_floor > 0.0 and frame_rms < self._vad_energy_floor:
            is_speech = False

        already_appended = False
        if is_speech and self._in_speech and self._silence_frames > 0 and self._vad_speech_return_frames > 1:
            # Always keep audio so genuine resumed speech (e.g. q11) is never lost.
            self._speech_buf.append(frame_s16)
            self._buf_total_frames += 1
            rel_floor = max(self._vad_energy_floor, self._utt_peak_rms * 0.025)
            if frame_rms >= rel_floor:
                self._resume_speech_frames += 1
                if self._resume_speech_frames < self._vad_speech_return_frames:
                    return
                # Confirmed real speech resumption.
                self._utt_peak_rms = max(self._utt_peak_rms, frame_rms)
                self._spec_noise_ok = False
                self._resume_speech_frames = 0
                self._quiet_tail_frames = 0
                await self._drop_spec(reason="speech_return")
                self._reset_text_endpoint()
                self._silence_frames = 0
                self._speech_frames += 1
                already_appended = True
            else:
                # Sub-threshold blip: fold tentative frames into silence without
                # cancelling _spec_task or SpecTurn.
                self._silence_frames += self._resume_speech_frames
                self._resume_speech_frames = 0
                is_speech = False
                # Process through silence branch below without re-appending frame.
                already_appended = True

        if is_speech:
            if self._silence_frames and not already_appended:
                # Speech came back: the speculative transcript was cut short.
                await self._drop_spec(reason="speech_return")
                self._reset_text_endpoint()
            if not already_appended:
                self._silence_frames = 0
                self._speech_frames += 1
                self._speech_buf.append(frame_s16)
                self._buf_total_frames += 1
            if self._in_speech:
                if frame_rms > self._utt_peak_rms:
                    self._utt_peak_rms = frame_rms
                if self._vad_quiet_tail_launch_frames > 0 and self._utt_peak_rms > 0.0:
                    if frame_rms < max(self._vad_energy_floor, self._utt_peak_rms * 0.015):
                        self._quiet_tail_frames += 1
                        if (
                            self._quiet_tail_frames >= self._vad_quiet_tail_launch_frames
                            and self._spec_task is None
                            and self._asr_inflight == 0
                            and len(self._speech_buf) >= 12
                            and self.state not in ("speaking", "thinking")
                        ):
                            self._launch_spec()
                    elif frame_rms >= max(self._vad_energy_floor, self._utt_peak_rms * 0.03):
                        self._quiet_tail_frames = 0
                        self._spec_noise_ok = False
                        if self._spec_task is not None:
                            await self._drop_spec(reason="overhang_speech_continue")
                        if (
                            self._asr_speech_warmup_ms > 0.0
                            and self.state == "listening"
                            and len(self._speech_buf) >= 6
                            and self._asr_inflight == 0
                        ):
                            now_w = time.perf_counter()
                            if (now_w - self._last_gpu_warmup_ts) * 1000.0 >= self._asr_speech_warmup_ms:
                                self._last_gpu_warmup_ts = now_w
                                wt = asyncio.create_task(self._warmup_asr_gpu())
                                self._bg_tasks.add(wt)
                                wt.add_done_callback(self._bg_tasks.discard)
                elif (
                    self._asr_speech_warmup_ms > 0.0
                    and self.state == "listening"
                    and len(self._speech_buf) >= 6
                    and self._asr_inflight == 0
                ):
                    now_w = time.perf_counter()
                    if (now_w - self._last_gpu_warmup_ts) * 1000.0 >= self._asr_speech_warmup_ms:
                        self._last_gpu_warmup_ts = now_w
                        wt = asyncio.create_task(self._warmup_asr_gpu())
                        self._bg_tasks.add(wt)
                        wt.add_done_callback(self._bg_tasks.discard)

            barge_need_frames = self.vad_onset_frames
            if barge_active and self._barge_min_frames > barge_need_frames:
                barge_need_frames = self._barge_min_frames
            intent = False
            if not self._in_speech and barge_active and self._probe_barge:
                intent = self._confirmed_barge()
                if intent:
                    barge_need_frames = self.vad_onset_frames
            if not self._in_speech and self._speech_frames >= barge_need_frames:
                if (
                    barge_active
                    and self._barge_prob_min > 0.0
                    and prob < self._barge_prob_min
                ):
                    # Not enough VAD confidence yet: keep buffering frames and
                    # retry on the next consecutive speech frame.
                    pass
                else:
                    if barge_active and getattr(self, "_barge_log_id", None):
                        early = intent and self._speech_frames < self._barge_min_frames
                        self._log_barge_candidate("intent_cut" if early else "vad_cut", prob, intent)
                    self._clear_barge_probe()
                    self._in_speech = True
                    self._speech_start_ts = time.perf_counter()
                    # Barge-in if assistant is currently thinking or speaking
                    if barge_active:
                        self.epoch += 1
                        self._cut_epoch = self.epoch
                        await self._cancel_active("speech_barge_in")
                    await self._set_state("listening", vad_prob=round(prob, 3))
            if (self._prefix_enabled and self._in_speech
                    and (len(self._speech_buf)-1)*self.td.hop_size < 28*16000 <= len(self._speech_buf)*self.td.hop_size):
                self._start_prefix()
            if self._speech_frames >= self.max_speech_frames:
                # A live SpecTurn was already dropped by the speech-return
                # branch above (or is discarded in _run_full_turn).  Do NOT
                # drop the provisional ASR task here: default-off must keep
                # the base behavior of reusing that transcript instead of a
                # duplicate full-buffer ASR request.
                await self._finalize_user_turn(trigger="max_speech_len")
                return
            if (
                self._edge_max_buf_frames > 0
                and self._buf_total_frames >= self._edge_max_buf_frames
            ):
                await self._finalize_user_turn(trigger="edge_max_buffer")
                return
        else:
            if self._in_speech:
                if not already_appended:
                    self._speech_buf.append(frame_s16)
                    self._buf_total_frames += 1
                if self._resume_speech_frames > 0:
                    self._silence_frames += self._resume_speech_frames
                    self._resume_speech_frames = 0
                self._silence_frames += 1
                if (
                    self._edge_max_buf_frames > 0
                    and self._buf_total_frames >= self._edge_max_buf_frames
                ):
                    await self._finalize_user_turn(trigger="edge_max_buffer")
                    return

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
                if self._speech_frames:
                    self._log_barge_candidate("silence_reset", intent=None)
                self._speech_frames = 0
                self._speech_buf.append(frame_s16)
                self._buf_total_frames += 1
                if self._probe_barge:
                    self._clear_barge_probe()
                    # Expire *all* unconfirmed speech, even after long bursts.
                    del self._speech_buf[:-4]
                    self._buf_total_frames = len(self._speech_buf)
                elif len(self._speech_buf) > 4:
                    self._speech_buf.pop(0)
                    self._buf_total_frames = max(0, self._buf_total_frames - 1)

    async def _finalize_user_turn(self, trigger: str) -> None:
        if not self._speech_buf:
            await self._drop_spec(reason="empty_finalize")
            self._reset_vad_buffers()
            return
        audio_s16 = np.concatenate(self._speech_buf)
        interrupted = getattr(self, "_cut_epoch", None) == self.epoch
        silence_at_finalize = self._silence_frames
        # Transfer only a completed prefix to a final request. Pending work is
        # cancelled at reset unless a provisional request already owns it.
        if self._prefix_task is not None and len(audio_s16) >= 28 * 16000:
            if self._spec_task is None and self._prefix_task.done():
                self._spec_task = asyncio.create_task(self._spec_asr(audio_s16, self._prefix_task))
            if self._spec_task is not None and self._prefix_task.done():
                self._prefix_task = None
        # Detach the provisional ASR task; the SpecTurn (if any) is handed to
        # _run_full_turn for adopt/discard, so do not drop it here.
        spec_task, self._spec_task = self._spec_task, None
        spec_noise_ok = bool(self._spec_noise_ok)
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

        if self._edge_noise_guard and not spec_noise_ok:
            hit, flat, zcr, n = self._edge_input_noise(audio_s16)
            if hit:
                if spec_task is not None and not spec_task.done():
                    spec_task.cancel()
                await self._await_tasks([spec_task], timeout=0.2)
                await self._drop_spec(reason="edge_noise_guard")
                print(
                    "[gw] edge_noise_guard drop speech=%.2fs flat=%.3f "
                    "zcr=%.3f active=%d trigger=%s"
                    % (len(audio_s16) / 16000.0, flat, zcr, n, trigger),
                    flush=True,
                )
                if self._active_task is not None and not self._active_task.done():
                    return
                await self._set_state("idle")
                return

        # Env-gated barge-in guard: while the assistant is thinking/speaking,
        # a short buffered utterance shorter than VAD_BARGE_MIN_FRAMES is a
        # backchannel or noise blip.  Drop it here (instead of finalizing a
        # new_turn that would cancel the active reply) when the endpoint
        # (explicit_eos / text_endpoint / vad_hangover) fires before the
        # speech duration reaches the threshold.  Default OFF: unchanged.
        if (
            self._barge_min_frames > 0
            and self.state in ("thinking", "speaking")
            and len(audio_s16) <= self._barge_min_frames * int(self.td.hop_size)
        ):
            if spec_task is not None and not spec_task.done():
                spec_task.cancel()
            await self._await_tasks([spec_task], timeout=0.2)
            if self._trace:
                self._trc(
                    "barge_short_ignored",
                    speech_ms=round(len(audio_s16) / 16.0, 1),
                    need_frames=self._barge_min_frames,
                    trigger=trigger,
                )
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
                audio_s16, my_epoch, t_turn_end, trigger, spec_task, spec_turn,
                **({"interrupted": True} if interrupted else {}),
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
        *, interrupted: bool = False,
    ) -> None:
        adopted = False
        try:
            await self._set_state("thinking", trigger=trigger)
            asr_data = None
            if spec_task is not None and self._asr_long_turn and len(audio_s16) >= 28 * 16000:
                # A cancelled speculative child may fall back to recomputation.
                # Cancelling this turn must instead propagate without a retry.
                result, = await asyncio.gather(spec_task, return_exceptions=True)
                if isinstance(result, dict):
                    asr_data = result
            elif spec_task is not None:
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
            route = getattr(self, "_no_tool", None)
            barge = getattr(self, "_barge_route", None) if interrupted else None
            ack = barge(user_text) if barge else None
            calc = getattr(self, "_calc", None)
            stage = ("local_reply" if ack or (route and route(user_text)) or (calc and calc(user_text))
                     else "llm_start")
            print(
                "[gw] %s at=%.1fms"
                % (stage, (time.perf_counter() - t_turn_end) * 1000.0),
                flush=True,
            )
            await self.send_json(
                {
                    "type": "asr_final",
                    "epoch": epoch,
                    "text": user_text,
                    "asr_ms": asr_ms,
                    "trigger": trigger,
                    **({"asr_segments": asr_data["asr_segments"]} if "asr_segments" in asr_data else {}),
                }
            )
            if not user_text:
                await self._set_state("idle")
                return

            adopt = False
            reason = "no_spec"
            if spec_turn is not None:
                if ack:
                    adopt, reason = False, "local_barge"
                else:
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
                **({"barge_ack": ack} if ack else {}),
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
        if ">" in t or "*" in t:
            t = AdaptiveClauseSplitter._read_operators(t)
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
        if os.getenv("TTS_PROTECT_NUMBERS") == "1":
            # A leading decimal or minus sign is content, not a list marker.
            t = re.sub(r"^\s*(?:[-*•·](?!\d|\.\d)|\d+\s*(?:\.(?!\d)|[、)）]))\s*", "", t)
        else:
            t = re.sub(r"^\s*(?:[-*•·]|\d+\s*[\.、)）])\s*", "", t)
        t = re.sub(r"[ \t]+", " ", t).strip()
        if t.count("“") != t.count("”"):
            # Unbalanced curly quotes from a clause boundary: convert an opening
            # quote into a short natural comma pause and drop a stray closing
            # quote so TTS never reads a dangling quote mark.  Keeping a comma
            # after e.g. "您刚才问的是“今天..." also removes the long leading
            # click/silence TTS produces for the unpunctuated variant.
            t = t.replace("“", "，").replace("”", "")
        t = re.sub(r"^[，,、；;：:》」』”\s]+", "", t)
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

    @staticmethod
    def _tts_pcm_active_ms(
        data: bytes, sr: int, threshold: float = 0.010, win_ms: float = 5.0
    ) -> float:
        if not data:
            return 0.0
        win = max(1, int(round(sr * win_ms / 1000.0)))
        n_win = (len(data) // 2) // win
        if n_win <= 0:
            return 0.0
        arr = np.frombuffer(data[: n_win * win * 2], dtype=np.int16).astype(np.float32)
        arr = arr.reshape(n_win, win) * (1.0 / 32768.0)
        rms = np.sqrt(np.mean(arr * arr, axis=1))
        return float(np.count_nonzero(rms > threshold)) * win_ms

    @staticmethod
    def _tts_robust_clean_text(text: str, *, ensure_period: bool = True) -> str:
        """Canonical, TTS-safe clause text (used only when TTS_ROBUST_STREAM=1)."""
        t = str(text or "")
        if not t:
            return t
        if ">" in t or "*" in t:
            t = AdaptiveClauseSplitter._read_operators(t)
        t = t.replace("\ufffd", "，")
        t = t.replace("\r\n", "\n").replace("\r", "\n")
        t = re.sub(r"\s*\n+\s*", "，", t)
        t = re.sub(r"[*_`#>]+", "", t)
        if os.getenv("TTS_PROTECT_NUMBERS") == "1":
            t = re.sub(r"(^|[，,、；;：:。！？!?])\s*[-•·]+(?!\d|\.\d)\s*", r"\1", t)
        else:
            t = re.sub(r"(^|[，,、；;：:。！？!?])\s*[-•·]+\s*", r"\1", t)
        t = re.sub(r"[ \t\u3000]+", " ", t)
        t = re.sub(r"\s*([，,、；;：:。！？!?])\s*", r"\1", t).strip()
        t = re.sub(r"[，,、；;：:\s]+$", "", t)
        t = re.sub(r"([。！？!?])(?:[。！？!?，,、；;：:]+)+$", r"\1", t)
        if t.count("“") != t.count("”"):
            t = t.replace("“", "，").replace("”", "")
            t = re.sub(r"^[，,、；;：:》」』”\s]+", "", t)
        if not t:
            return ""
        if ensure_period and t[-1] not in "。！？!?.":
            t += "。"
        return t

    @staticmethod
    def _tts_candidate_priority(clause: str, base: str) -> List[str]:
        """Punctuation/structure-based candidate order (no text lookup).

        Chosen from NX TTS probes (runs/probe-natural1..3): standard terminal
        punctuation keeps pitch/timbre consistent across independently
        synthesized clauses; non-standard tails such as ``。，。``/``！。`` stay
        as fallbacks for onset/EOS retries.
        """
        raw_clause = str(clause or "").strip()
        s = str(base or "")
        if raw_clause and raw_clause[0] == "》":
            # Closing bracket of a title cut across clauses: the TTS text has
            # the stray bracket stripped (see _tts_sanitize_text), so treat the
            # clause as a fresh statement instead of an orphaned quote tail.
            return ["period", "period_comma_period", "bang", "bang_period", "raw"]
        if raw_clause and raw_clause[0] in "”」』）)":
            # Orphan closing quote/bracket from a clause cut just after a
            # sentence stop inside quotes: TTS text strips the stray mark and
            # renders the fragment as a plain statement.
            return ["period", "period_comma_period", "bang", "bang_period", "raw"]
        if raw_clause and raw_clause[0] in "、，,。！？!?":
            return ["period", "period_comma_period", "bang", "bang_period", "raw"]
        if "《" in s and "》" not in s:
            # First clause hard-cut inside a book title: close the bracket so
            # the TTS request is a complete title (probe_natural3: closed
            # title 129 Hz, 5 ms lead, tight range) instead of a dangling ``《``.
            return ["title_closed", "period", "raw", "bang", "bang_period",
                    "period_comma_period"]
        if raw_clause.endswith(("。", ".")):
            # Plain full stop first for every declarative clause (short or
            # long, list or not).  probe_natural2/3: plain ``。`` gives the
            # closest F0 match across clauses and the shortest onset lead.
            return ["period", "period_comma_period", "bang_period", "bang", "raw"]
        if raw_clause.endswith(("！", "!")):
            # When TTS_SOFTEN_BANG=1, prefer declarative ``。`` first to soften
            # terminal exclamation pitch spikes while keeping ``bang`` right
            # behind as the first retry fallback (UI/JSONL keep ``！``).
            # Double terminal marks such as ``！。`` remain retry fallbacks only.
            if os.environ.get("TTS_SOFTEN_BANG", "0") == "1":
                return ["period", "bang", "period_comma_period", "bang_period", "raw"]
            return ["bang", "period", "period_comma_period", "bang_period", "raw"]
        if re.search(r"[。！？!?].+", s):
            return ["bang", "period_comma_period", "period", "raw", "bang_period"]
        if raw_clause.endswith(("，", ",")):
            # Preserve natural comma intonation on continuation clauses when enabled
            # (fixes forcing Clause-0 "今天天气晴朗，" to a creaky full-stop "今天天气晴朗。").
            # Keep "period" immediately behind as the retry fallback.
            if os.environ.get("TTS_PRESERVE_COMMA", "1") == "1":
                return ["comma", "period", "period_comma_period", "bang", "bang_period", "raw"]
            return ["period", "period_comma_period", "bang", "bang_period", "raw"]
        if raw_clause.endswith(("？", "?")):
            return ["period", "bang", "bang_period", "period_comma_period", "raw"]
        if raw_clause.endswith("、"):
            if len(raw_clause) <= 6:
                return ["bang_period", "period_comma_period", "period", "bang", "raw"]
            # Enumeration-comma clause: prefer the raw continuation (the
            # sanitized comma tail is stripped, so this is the clause text
            # without an injected statement period). On NX this avoids the
            # ~250-450 ms leading-silence failure mode seen when a comma-cut
            # list clause is forced into a period form, and keeps the list
            # intonation natural across the next clause boundary.  Only use
            # raw when the clause already contains an inner soft separator;
            # a bare long fragment ending in 、 stays on the conservative
            # period-first path.
            if any(ch in "，,；;：:、" for ch in raw_clause[:-1]):
                return ["raw", "period", "bang_period", "bang", "period_comma_period"]
            return ["period", "bang_period", "period_comma_period", "bang", "raw"]
        # Unpunctuated fragment.
        if raw_clause.startswith(("为什么", "怎么", "什么", "哪", "谁", "几", "多少", "是不是", "能否", "可否", "吗")):
            # Question-mark candidate gives natural question prosody without
            # the high raw pitch (probe_natural3: question form 130 Hz /
            # 5 ms lead vs raw 173 Hz / 75 ms lead).
            return ["question", "period", "raw", "period_comma_period", "bang", "bang_period"]
        if re.search(r"[A-Za-z]", raw_clause):
            return ["period", "period_comma_period", "bang", "raw", "bang_period"]
        if len(raw_clause) <= 4:
            # Very short unpunctuated fragments stream cleanly without a
            # forced stop (probe_natural3: 112-124 Hz, 75-90 ms lead).
            return ["raw", "period", "bang", "bang_period", "period_comma_period"]
        # Strict generic arithmetic expression (digits/Chinese numerals joined
        # by + - * / = or 加/减/乘/除/等于): a bare trailing ！ ends speech
        # closest to the audio tail and removes the trailing pause that plain
        # 。 can leave on short equations.  NX probe_variants2 (index 17)
        # confirmed complete Q1OK, CER 0.0, 40 ms lead / 70 ms trail, no
        # internal pause for the bare-！ variant.
        if len(raw_clause) <= 12:
            s_core = s.rstrip("，,、；;：:。！？!?. ")
            if re.match(
                r"^[一二三四五六七八九十百千万零两0-9]+(?:(?:加|减|乘|除|等于|[+\-*/=＝])[一二三四五六七八九十百千万零两0-9]+)+$",
                s_core,
            ):
                return ["bang", "period", "raw", "bang_period", "period_comma_period"]
        return ["period", "period_comma_period", "bang", "raw", "bang_period"]

    @staticmethod
    def _pcm_fade_in(pcm_bytes: bytes, n_samples: int = 48) -> bytes:
        """Apply a short half-Hann fade-in at a trimmed PCM boundary."""
        if not pcm_bytes or n_samples <= 0 or len(pcm_bytes) < 2:
            return pcm_bytes
        arr = np.frombuffer(pcm_bytes, dtype="<i2").astype(np.float32).copy()
        m = min(int(n_samples), arr.size)
        if m <= 0:
            return pcm_bytes
        w = 0.5 * (1.0 - np.cos(np.pi * np.arange(m, dtype=np.float32) / float(m)))
        arr[:m] *= w
        return np.clip(np.rint(arr), -32768.0, 32767.0).astype("<i2").tobytes()

    @staticmethod
    def _pcm_fade_out(pcm_bytes: bytes, n_samples: int = 48) -> bytes:
        """Apply a short half-Hann fade-out at a truncated PCM boundary."""
        if not pcm_bytes or n_samples <= 0 or len(pcm_bytes) < 2:
            return pcm_bytes
        arr = np.frombuffer(pcm_bytes, dtype="<i2").astype(np.float32).copy()
        m = min(int(n_samples), arr.size)
        if m <= 0:
            return pcm_bytes
        w = 0.5 * (1.0 + np.cos(np.pi * np.arange(m, dtype=np.float32) / float(m)))
        arr[-m:] *= w
        return np.clip(np.rint(arr), -32768.0, 32767.0).astype("<i2").tobytes()

    @staticmethod
    def _pcm_ramp_from_sample(start_sample: int, nbytes: int, n_samples: int = 48) -> bytes:
        """Zero PCM packet whose leading samples decay smoothly from start_sample to 0."""
        ns = max(1, nbytes // 2)
        arr = np.zeros(ns, dtype="<i2")
        m = min(int(n_samples), ns)
        if m > 0 and start_sample != 0:
            # Cosine decay strictly from start_sample (idx 0) to 0 (idx m).
            t = np.arange(1, m + 1, dtype=np.float32) / float(m)
            w = 0.5 * (1.0 + np.cos(np.pi * t))
            arr[:m] = np.clip(np.rint(float(start_sample) * w), -32768.0, 32767.0).astype("<i2")
        return arr.tobytes()

    @staticmethod
    def _tts_confirm_burst_choice(
        trigger_audio_ms: float,
        default_windows: int,
        *,
        prebuf_first: bool = False,
        prebuf_skip_max_ms: float = 0.0,
        jitter_target_ms: float = 0.0,
        win_ms: float = 5.0,
        piecewise_sch5: bool = False,
    ) -> int:
        """Pick the minimum first-packet burst for a confirmed onset.

        Under the Round 4 clause-0 schedule ``1,1,1,1,2,3``, the non-underrun
        cushion floor ``C_k_min`` grows with confirmation audio time (75/90/
        115/140/190 ms across buckets <=80/160/240/320/>320 ms).  When the
        first-clause adaptive prebuffer target already covers ``C_k_min``,
        skip backfill completely (return 0) so no extra leading silence is
        added.  Otherwise extend only to ``C_k_min`` (capped by
        ``default_windows``) so neither early nor late confirmations underrun.
        """
        if prebuf_first and prebuf_skip_max_ms > 0.0 and trigger_audio_ms <= prebuf_skip_max_ms:
            if piecewise_sch5:
                if trigger_audio_ms <= 80.0:
                    cmin_ms = 75.0
                elif trigger_audio_ms <= 160.0:
                    cmin_ms = 90.0
                elif trigger_audio_ms <= 240.0:
                    cmin_ms = 115.0
                elif trigger_audio_ms <= 320.0:
                    cmin_ms = 140.0
                else:
                    cmin_ms = 190.0
                if jitter_target_ms >= cmin_ms - 1e-6:
                    return 0
                need = int(math.ceil(cmin_ms / max(1e-6, win_ms) - 1e-6))
                return min(default_windows, need)
            return 0
        return default_windows

    @staticmethod
    def _tts_confirm_flush_floor(
        flags: List[bool],
        post_windows: int = 0,
        *,
        horizon: int = 10,
        gap_windows: int = 4,
        preroll_windows: int = 6,
        min_burst_windows: int = 0,
    ) -> int:
        """Pick the first buffered pre-confirmation window to flush.

        With TTS_CONFIRM_ONSET=1 the gateway buffers all windows until the
        onset confirmation gate opens (4 active windows in the last 10 by
        default).  On confirmation, trim leading silence down to a preroll
        before the start of the confirmed onset cluster (a short click +
        long silence before confirmation is dropped).  When the first packet
        would otherwise be shorter than ``min_burst_windows`` (e.g. the gate
        opened near the end of a worker chunk), extend backward over
        buffered silence so playback can bridge the ~164 ms worker chunk
        cadence without an underrun.  Extension never crosses an active
        window.
        """
        n = len(flags)
        if n <= 0:
            return 0
        cluster = n - 1
        sil_run = 0
        low = max(0, n - horizon)
        j = n - 2
        while j >= low:
            if flags[j]:
                cluster = j
                sil_run = 0
            else:
                sil_run += 1
                if sil_run >= gap_windows:
                    break
            j -= 1
        floor = cluster
        steps = 0
        k = cluster - 1
        while k >= 0 and steps < preroll_windows and not flags[k]:
            floor = k
            k -= 1
            steps += 1
        if min_burst_windows > 0:
            available = (n - floor) + max(0, post_windows)
            while (
                floor > 0
                and available < min_burst_windows
                and not flags[floor - 1]
            ):
                floor -= 1
                available += 1
        return floor

    def _tts_robust_candidates(self, clause: str) -> List[str]:
        base = self._tts_clause_base(clause)
        clean = self._tts_robust_clean_text(base)
        raw = self._tts_robust_clean_text(base, ensure_period=False)
        out: List[str] = []
        max_cands = 16

        def add(cand: str) -> None:
            if cand and cand not in out and len(out) < max_cands:
                out.append(cand)

        # Inner-pause merged variants stay first (preserves the existing
        # clause-joining behavior); normal variants remain as fallbacks.
        # Keep question marks: replacing an internal ``？`` with a comma
        # changed the prosody of q05/q10 (probe_natural2: natural question
        # F0 121.5/125.7 vs comma 129.4/134.8).
        soften_bang = os.environ.get("TTS_SOFTEN_BANG", "0") == "1"
        if os.environ.get("TTS_INNER_PAUSE") == "1" and clean:
            merged = re.sub(r"[。！!]+", "，", clean[:-1]) + clean[-1]
            if merged != clean:
                if soften_bang and merged[-1] in "！!":
                    add(merged[:-1] + "。")
                add(merged)
                if os.getenv("TTS_KEEP_JOINED") == "1":
                    core_m = merged[:-1].rstrip("，、；：,;: ")
                    if core_m:
                        marks = (
                            ("。", "！", "，。", "。，。")
                            if soften_bang
                            else ("！", "。", "，。", "。，。")
                        )
                        for mark in marks:
                            add(core_m + mark)

        named: Dict[str, str] = {}
        if clean:
            if soften_bang and clean.endswith(("！", "!")):
                core_p = clean.rstrip("。！？!?.")
                named["period"] = (core_p + "。") if core_p else clean
            else:
                named["period"] = clean
        if raw and raw != clean:
            named["raw"] = raw
        if clean:
            core = clean.rstrip("。！？!?.")
            if core:
                # Question form is available for any clause so an unpunctuated
                # question fragment can use ``？`` instead of raw pitch.
                named.setdefault("question", core + "？")
                named["comma"] = core + "，"
                named["bang"] = core + "！"
                named["comma_period"] = core + "，。"
                named["period_comma_period"] = core + "。，。"
                named["bang_period"] = core + "！。"
                plain = re.sub(r"[^\w\u4e00-\u9fff]+", "", core)
                if plain and not (
                    os.getenv("TTS_PROTECT_NUMBERS") == "1" and re.search(r"\d", core)
                ):
                    named["plain"] = plain + "。"
        if "《" in base and "》" not in base:
            # First clause hard-cut inside a title (``推荐《小王子``): close the
            # bracket as a complete title; probe_natural3 showed ``推荐《小王子》``
            # keeps F0 129 Hz with 5 ms lead (no dangling ``《`` excursion).
            title_core = base.rstrip("。！？!?.，,、；;：: ")
            if title_core and "》" not in title_core:
                named["title_closed"] = title_core + "》"

        priority_env = os.environ.get("TTS_CAND_PRIORITY", "").strip()
        if priority_env and priority_env != "auto":
            order = [x.strip() for x in priority_env.split(",") if x.strip()]
        else:
            order = self._tts_candidate_priority(clause, base)
        for name in order:
            if name in named:
                add(named.pop(name))
        for name in (
            "period", "bang_period", "period_comma_period", "bang",
            "comma_period", "raw", "plain", "question",
        ):
            if name in named:
                add(named.pop(name))
        for cand in list(named.values()):
            add(cand)
        try:
            for cand in self._tts_clause_candidates(clause):
                add(cand)
        except Exception:
            pass
        return out or ([clean] if clean else [str(clause)])

    def _tts_retry_current(self, epoch: int, owner: Optional[SpecTurn]) -> bool:
        # The producer keeps its original shadow epoch across adoption. A
        # replacement, unadopted shadow or cancelled child cannot extend it.
        task = asyncio.current_task()
        if task is None or getattr(task, "cancelling", lambda: 0)():
            return False
        if owner is None:
            return self.epoch == epoch
        return (self._spec_alive(owner) and owner.state == SPEC_S3_ADOPTED
                and owner.live and owner.epoch == epoch and owner.tts_task is task
                and owner.adopted_epoch == self.epoch)

    async def _tts_stream_clause_robust(
        self,
        clause: str,
        epoch: int,
        clause_idx: int,
        meta: Optional[Dict[str, Any]] = None,
        *, owner: Optional[SpecTurn] = None, first_audio: bool = False,
    ):
        """Robust streaming TTS clause consumer (env-gated TTS_ROBUST_STREAM=1).

        Differences vs the legacy path (all only active with the env gate ON):
        - canonical punctuation / markdown-cleaned candidates are tried first
          (fixes E's ``。、。。`` / colon double-punctuation silent clauses even
          when TTS_PUNCT_DEDUP is OFF);
        - an all-silent / no-onset request never yields silence as if it were
          valid speech; after bounded candidate retries it returns ``failed``;
        - trailing silence is held back instead of being streamed immediately,
          and internal/trailing silence is capped to TTS_ROBUST_GAP_CAP_MS;
        - a partial clause that already emitted speech is not retried (avoids
          duplicated spoken prefixes); tail abort just drops the held tail.
        """
        loop = asyncio.get_running_loop()
        t_gen = time.perf_counter()
        host, port = self._tts_stream_host, self._tts_stream_port
        sr = int(getattr(self, "tts_stream_sr", 24000) or 24000)
        threshold = float(os.environ.get("TTS_TRIM_THRESHOLD", "0.010"))
        preroll_ms = float(os.environ.get("TTS_TRIM_PREROLL_MS", "30"))
        abort_ms = float(os.environ.get("TTS_RETRY_ABORT_MS", "900"))
        tail_abort_ms = float(os.environ.get("TTS_TAIL_ABORT_MS", "600"))
        stall_ms = max(
            tail_abort_ms,
            float(os.environ.get("TTS_ROBUST_STALL_MS", "1200")),
        )
        gap_cap_ms = max(0.0, float(os.environ.get("TTS_ROBUST_GAP_CAP_MS", "180")))
        # Opt-in zero-PCM cushion appended to the first clause after a
        # successful stream.  It fills the LLM-resume gap / worker's short
        # onset packet without changing TTFA or shifting later clause starts.
        pad_base_ms = 0.0
        pad_latin_ms = 0.0
        if clause_idx == 0:
            max_pad_ms = 500.0
            try:
                pad_base_ms = float(
                    os.environ.get("TTS_CLAUSE0_TAIL_PAD_MS", "0") or "0"
                )
                if not math.isfinite(pad_base_ms):
                    raise ValueError("non-finite pad")
                pad_base_ms = max(0.0, min(max_pad_ms, pad_base_ms))
            except Exception:
                pad_base_ms = 0.0
            try:
                pad_latin_ms = float(
                    os.environ.get("TTS_CLAUSE0_TAIL_PAD_LATIN_MS", "")
                    or str(pad_base_ms)
                )
                if not math.isfinite(pad_latin_ms):
                    raise ValueError("non-finite latin pad")
                pad_latin_ms = max(0.0, min(max_pad_ms, pad_latin_ms))
            except Exception:
                pad_latin_ms = pad_base_ms
        win_ms = 5.0
        win = max(1, int(round(sr * win_ms / 1000.0)))
        win_bytes = win * 2
        cap_windows = int(round(gap_cap_ms / win_ms)) if gap_cap_ms > 0.0 else 0
        preroll_windows = max(0, int(round(preroll_ms / win_ms)))
        completion = os.environ.get("TTS_COMPLETION_V1") == "1"
        stream_quiet = os.environ.get("TTS_STREAM_QUIET") == "1"
        # Joint68 paced silence (env opt-in): when TTS_STREAM_QUIET trims a
        # silence run past TTS_ROBUST_GAP_CAP_MS, keep enough of the dropped
        # natural silence to cover the expected next-chunk cadence, measured
        # against real yield wall time.  This prevents underruns from trimmed
        # short packets (e.g. 30 ms + 25 ms) without globally forwarding long
        # dead-air pauses (which would inflate speech onset delay).
        pace_silence = os.environ.get("TTS_PACE_SILENCE") == "1"
        try:
            pace_cadence_ms = max(
                0.0, float(os.environ.get("TTS_PACE_CADENCE_MS", "170") or "170")
            )
        except Exception:
            pace_cadence_ms = 170.0
        try:
            pace_reserve_ms = max(
                0.0,
                float(os.environ.get("EDGE_TTS_JITTER_TARGET_MS", "0") or "0"),
            )
        except Exception:
            pace_reserve_ms = 0.0
        if pace_reserve_ms <= 0.0:
            try:
                pace_reserve_ms = max(
                    0.0,
                    float(os.environ.get("EDGE_TTS_PREBUFFER_MS", "0") or "0"),
                )
            except Exception:
                pace_reserve_ms = 0.0
        pace_here = bool(pace_silence and stream_quiet)
        # Minimum first-packet duration when a confirmed onset is flushed.
        # The full target covers the steady worker chunk cadence (defaults to
        # the jitter target).  While the native worker is still emitting its
        # early single-frame chunks, TTS_CONFIRM_SHORT_BURST_MS may use a
        # shorter burst for trigger packets whose end audio time is at most
        # TTS_CONFIRM_SHORT_MAX_AUDIO_MS; later/long-leading-silence packets
        # keep the full burst so a steady 2/3-frame chunk gap cannot underrun.
        try:
            confirm_min_burst_ms = max(
                0.0,
                float(
                    os.environ.get("TTS_CONFIRM_MIN_BURST_MS", "")
                    or pace_reserve_ms
                ),
            )
        except Exception:
            confirm_min_burst_ms = pace_reserve_ms
        min_burst_windows = (
            int(math.ceil(confirm_min_burst_ms / win_ms - 1e-6))
            if confirm_min_burst_ms > 0.0 else 0
        )
        try:
            short_confirm_max_ms = max(
                0.0,
                float(os.environ.get("TTS_CONFIRM_SHORT_MAX_AUDIO_MS", "0") or "0"),
            )
        except Exception:
            short_confirm_max_ms = 0.0
        try:
            short_confirm_ms = max(
                0.0,
                float(
                    os.environ.get("TTS_CONFIRM_SHORT_BURST_MS", "")
                    or confirm_min_burst_ms
                ),
            )
        except Exception:
            short_confirm_ms = confirm_min_burst_ms
        short_burst_windows = (
            int(math.ceil(short_confirm_ms / win_ms - 1e-6))
            if short_confirm_max_ms > 0.0 and short_confirm_ms > 0.0
            else min_burst_windows
        )
        # TTS_FAST_ONSET: release an already-buffered onset once two
        # active 5 ms windows occur within the last 100 ms, instead of
        # waiting for the 4-of-last-10 (20 ms / 50 ms) gate. Emitted
        # PCM bytes and trimming are unchanged; only yield time moves.
        # An isolated click never confirms (all-silent/click-only
        # clauses still abort/retry exactly as in the base).
        fast_onset = os.getenv("TTS_FAST_ONSET") == "1"
        try:
            prebuf_first = bool(
                first_audio and (
                    float(os.environ.get("EDGE_TTS_JITTER_TARGET_MS", "0") or "0") > 0.0
                    or float(os.environ.get("EDGE_TTS_PREBUFFER_MS", "0") or "0") > 0.0
                )
            )
        except Exception:
            prebuf_first = False
        try:
            prebuf_skip_max_ms = max(
                0.0,
                float(
                    os.environ.get("TTS_CONFIRM_PREBUF_SKIP_MAX_AUDIO_MS", "0")
                    or "0"
                ),
            )
        except Exception:
            prebuf_skip_max_ms = 0.0
        candidates = self._tts_robust_candidates(clause)
        if meta is None:
            meta = {}
        meta["failed"] = True
        meta["tail_cut"] = False
        meta["attempts"] = 0
        meta.pop("hint42", None)
        if isinstance(meta, hint42.Meta):
            meta.pending = None
        hints = getattr(self, "_hint42", None)
        trial = hints.begin(clause, candidates, (host, port, sr, threshold, preroll_ms,
                            abort_ms, stall_ms, gap_cap_ms), meta) if hints else None
        if trial:
            candidates = trial.ordered(candidates)
        # One longer listen only after every normal candidate failed silently.
        # Clause 0 joins when explicitly enabled so a no-onset first clause
        # can still fall back to a longer listen instead of failing the turn.
        late_retry = (
            os.getenv("TTS_LATE_ONSET_RETRY") == "1"
            and (clause_idx > 0 or os.getenv("TTS_LATE_ONSET_RETRY_CLAUSE0") == "1")
            and completion and sr == 24000 and 0 < abort_ms < 880
            and os.getenv("TTS_CONFIRM_ONSET") == "1"
            and os.getenv("TTS_STOP_SILENCE") == "1"
        )
        best_late_text: Optional[str] = None
        best_late_score = -1
        best_late_lead = 10 ** 9
        meta["candidates"] = list(candidates)
        meta.pop("error", None)
        inc = getattr(self, "_tts_inc", None)
        dec = getattr(self, "_tts_dec", None)
        counted = False
        if callable(inc):
            inc()
            counted = True
        try:
            for attempt, tts_text in enumerate(candidates):
                if trial and self._hint42 is not hints:
                    raise asyncio.CancelledError
                meta["attempts"] = attempt + 1
                silent = eos = False
                quiet_only = True
                sock = None
                emitted = False
                # Buffer until at least 20 ms of active windows have accumulated.
                # Preserve the original PCM, including weak initial consonants.
                pending_onset = []
                unconf_buf: List[Tuple[bytes, bool]] = []
                confirm_horizon = 20 if fast_onset else 10
                onset_windows = []
                checked_windows = 0
                confirmed = False
                confirm_onset = os.getenv("TTS_CONFIRM_ONSET") == "1"
                tail_aborted = False
                failed_error: Optional[str] = None
                attempt_active = 0
                attempt_first_act_ms: Optional[float] = None
                attempt_win_idx = 0
                pace_t0: Optional[float] = None
                pace_out_ms = 0.0
                pace_credit_ms = 0.0
                try:
                    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    sock.setblocking(False)
                    try:
                        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    except OSError:
                        pass
                    await asyncio.wait_for(
                        loop.sock_connect(sock, (host, port)), timeout=30.0
                    )
                    request = {"text": tts_text}
                    if completion:
                        request["completion_v1"] = True
                    first_sched = os.environ.get("TTS_FIRST_CLAUSE_WINDOW_SCHEDULE", "").strip()
                    if first_sched:
                        request["window_schedule"] = first_sched if first_audio else "default"
                    if os.environ.get("APXINF_QWEN3TTS_TURN_CONTINUE") == "1":
                        request["continue_turn"] = bool(clause_idx > 0 and attempt == 0)
                    # Opt in only for this exact 24 kHz robust stream contract.
                    # A legacy worker ignores the extra field.
                    if os.environ.get("TTS_STOP_SILENCE") == "1" and sr == 24000:
                        request["stop_silence_v1"] = [threshold, abort_ms, stall_ms]
                        request["onset_confirm_v1"] = [
                            1 if confirm_onset else 0,
                            1 if fast_onset else 0,
                        ]
                    req = (json.dumps(request, ensure_ascii=False) + "\n").encode("utf-8")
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
                    rem = bytearray()
                    pending_win: List[bytes] = []
                    lead_ms = 0.0
                    held_sil = bytearray()
                    tail_sil_ms = 0.0
                    sil_dropped = False
                    last_real_sample = 0
                    fade_n = self._tts_boundary_fade_samples
                    trimming = True
                    while True:
                        while len(buf) < 4:
                            chunk = await asyncio.wait_for(
                                loop.sock_recv(sock, 65536), timeout=60.0
                            )
                            if not chunk:
                                break
                            buf.extend(chunk)
                        if len(buf) < 4:
                            if completion:
                                failed_error = "short_header" if buf else "stream_eof"
                            break
                        n = struct.unpack_from("<I", buf, 0)[0]
                        del buf[:4]
                        if n == 0:
                            if completion:
                                # A legacy zero cannot confirm EOS. A v1 worker
                                # sends zero and status in the same sendall.
                                while len(buf) < 4:
                                    chunk = await asyncio.wait_for(
                                        loop.sock_recv(sock, 4 - len(buf)), timeout=2.0
                                    )
                                    if not chunk:
                                        break
                                    buf.extend(chunk)
                                if len(buf) < 4:
                                    failed_error = "short_status" if buf else "missing_status"
                                else:
                                    eos = buf == b"Q1OK"
                                    failed_error = {
                                        b"Q1OK": None, b"Q1NO": "worker_incomplete",
                                        b"Q1ER": "worker_error", b"Q1ST": "worker_stop",
                                    }.get(bytes(buf[:4]), "invalid_status")
                            break
                        if completion and (n % 2 or n > 16 * 1024 * 1024):
                            failed_error = "invalid_frame_length"
                            break
                        while len(buf) < n:
                            chunk = await asyncio.wait_for(
                                loop.sock_recv(sock, max(65536, n - len(buf))),
                                timeout=60.0,
                            )
                            if not chunk:
                                break
                            buf.extend(chunk)
                        if len(buf) < n:
                            if completion:
                                failed_error = "short_body"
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
                        rem.extend(body)
                        nwin = len(rem) // win_bytes
                        if nwin <= 0:
                            continue
                        data = bytes(rem[: nwin * win_bytes])
                        del rem[: nwin * win_bytes]
                        arr = (
                            np.frombuffer(data, dtype=np.int16)
                            .astype(np.float32)
                            .reshape(nwin, win)
                            * (1.0 / 32768.0)
                        )
                        rms = np.sqrt(np.mean(arr * arr, axis=1))
                        if trial and quiet_only and not emitted:
                            # Inspect the entire triggering packet, even windows beyond 640 ms.
                            quiet_only = not bool(np.any(rms > threshold))
                        out = bytearray()
                        chunk_seq: List[Tuple[bytes, bool]] = []
                        for wi in range(nwin):
                            w = data[wi * win_bytes : (wi + 1) * win_bytes]
                            act = float(rms[wi]) > threshold
                            attempt_win_idx += 1
                            if act:
                                attempt_active += 1
                                if attempt_first_act_ms is None:
                                    attempt_first_act_ms = (attempt_win_idx - 1) * win_ms
                            if confirm_onset and not confirmed:
                                checked_windows += 1
                                onset_windows.append(act)
                                keep = 20 if fast_onset else 10
                                while len(onset_windows) > keep:
                                    onset_windows.pop(0)
                                confirmed = sum(onset_windows[-10:]) >= 4
                                if fast_onset and not confirmed and act:
                                    confirmed = sum(onset_windows[-20:]) >= 2
                                unconf_buf.append((w, act))
                                # Buffer every pre-confirmation window,
                                # including an isolated leading click: nothing
                                # escapes until the confirmation gate opens.
                                if not confirmed:
                                    if not act:
                                        lead_ms += win_ms
                                    continue
                                trimming = False
                                tail_sil_ms = 0.0
                                lead_ms = float(checked_windows) * win_ms
                                # The triggering window is carried in
                                # unconf_buf and flushed at packet end.
                                continue
                            if trimming:
                                if not act:
                                    lead_ms += win_ms
                                    pending_win.append(w)
                                    if len(pending_win) > preroll_windows:
                                        pending_win.pop(0)
                                    # Joint71: mirror the worker's packet-boundary
                                    # abort decision.  Breaking mid-packet here
                                    # let the worker confirm on a late active
                                    # window in the same packet while the gateway
                                    # closed the socket (BrokenPipe / retry).
                                    if not confirm_onset and lead_ms >= abort_ms:
                                        break
                                else:
                                    for pw in pending_win:
                                        out.extend(pw)
                                        if pace_here:
                                            chunk_seq.append((pw, True))
                                    pending_win.clear()
                                    out.extend(w)
                                    if pace_here:
                                        chunk_seq.append((w, True))
                                    trimming = False
                                    # Commit only when a packet leaves this generator.
                            else:
                                if act:
                                    if held_sil:
                                        out.extend(held_sil)
                                        held_sil.clear()
                                    if sil_dropped and fade_n > 0:
                                        w = self._pcm_fade_in(w, fade_n)
                                    sil_dropped = False
                                    out.extend(w)
                                    if pace_here:
                                        chunk_seq.append((w, True))
                                    tail_sil_ms = 0.0
                                else:
                                    tail_sil_ms += win_ms
                                    if tail_sil_ms >= stall_ms:
                                        tail_aborted = True
                                        break
                                    if stream_quiet:
                                        # Forward a bounded natural pause without waiting
                                        # for the next voiced frame. On a tail abort this
                                        # may forward up to gap_cap_ms of additional silence.
                                        if tail_sil_ms <= cap_windows * win_ms:
                                            if fade_n > 0 and tail_sil_ms >= cap_windows * win_ms - 1e-6:
                                                w = self._pcm_fade_out(w, fade_n)
                                            out.extend(w)
                                            if pace_here:
                                                chunk_seq.append((w, True))
                                        else:
                                            sil_dropped = True
                                            if pace_here:
                                                chunk_seq.append((w, False))
                                    elif len(held_sil) < cap_windows * win_bytes:
                                        held_sil.extend(w)
                        if not emitted and confirm_onset:
                            if not confirmed:
                                if tail_aborted or checked_windows * win_ms >= abort_ms:
                                    break
                                continue
                            # Confirmation opened on this packet: trim to the
                            # onset cluster, extend over buffered silence if
                            # the first burst would be shorter than the
                            # worker's chunk cadence, then flush as one burst.
                            flags = [bool(a) for _, a in unconf_buf]
                            if flags:
                                lead_now_ms = 0.0
                                if owner is None or getattr(owner, "live", False):
                                    try:
                                        lead_now_ms = max(
                                            0.0,
                                            float(
                                                self._playout_est.lead_ms(
                                                    time.perf_counter()
                                                )
                                            ),
                                        )
                                    except Exception:
                                        lead_now_ms = 0.0
                                lead_windows = (
                                    int(lead_now_ms / win_ms)
                                    if win_ms > 0 else 0
                                )
                                trigger_audio_ms = len(flags) * win_ms
                                burst_windows = (
                                    short_burst_windows
                                    if short_confirm_max_ms > 0.0
                                    and trigger_audio_ms <= short_confirm_max_ms
                                    else min_burst_windows
                                )
                                first_sched = os.environ.get("TTS_FIRST_CLAUSE_WINDOW_SCHEDULE", "").strip()
                                burst_windows = self._tts_confirm_burst_choice(
                                    trigger_audio_ms,
                                    burst_windows,
                                    prebuf_first=prebuf_first,
                                    prebuf_skip_max_ms=prebuf_skip_max_ms,
                                    jitter_target_ms=pace_reserve_ms,
                                    win_ms=win_ms,
                                    piecewise_sch5=(first_sched == "1,1,1,1,2,3"),
                                )
                                eff_min = max(0, burst_windows - lead_windows)
                                post_windows = len(out) // win_bytes if out else 0
                                floor = self._tts_confirm_flush_floor(
                                    flags,
                                    post_windows,
                                    horizon=confirm_horizon,
                                    gap_windows=4,
                                    preroll_windows=preroll_windows,
                                    min_burst_windows=eff_min,
                                )
                                if floor < len(unconf_buf):
                                    prefix = b"".join(
                                        pw for pw, _ in unconf_buf[floor:]
                                    )
                                    if pace_here:
                                        chunk_seq = [
                                            (pw, True)
                                            for pw, _ in unconf_buf[floor:]
                                        ] + chunk_seq
                                    out = bytearray(prefix) + out
                            unconf_buf.clear()
                            if out:
                                pkt0 = bytes(out)
                                if fade_n > 0:
                                    pkt0 = self._pcm_fade_in(pkt0, fade_n)
                                pending_onset.append(pkt0)
                            emitted = True
                            now_y = time.perf_counter()
                            first_burst = pace_t0 is None
                            if pace_here and first_burst:
                                pace_t0 = now_y
                            burst_ms = 0.0
                            for packet in pending_onset:
                                if packet and len(packet) >= 2:
                                    last_real_sample = struct.unpack_from("<h", packet, len(packet) - 2)[0]
                                yield packet
                                burst_ms += len(packet) * 500.0 / sr
                            pending_onset.clear()
                            if pace_here:
                                if first_burst:
                                    pace_credit_ms = max(
                                        0.0, pace_reserve_ms - burst_ms
                                    )
                                pace_out_ms += burst_ms
                        elif out:
                            emitted = True
                            if pace_here:
                                now_y = time.perf_counter()
                                base_ms = len(out) * 500.0 / sr
                                if pace_t0 is None:
                                    pace_t0 = now_y
                                    pace_credit_ms = max(
                                        0.0, pace_reserve_ms - base_ms
                                    )
                                    pace_out_ms += base_ms
                                    pkt_y = bytes(out)
                                    if pkt_y and len(pkt_y) >= 2:
                                        last_real_sample = struct.unpack_from("<h", pkt_y, len(pkt_y) - 2)[0]
                                    yield pkt_y
                                else:
                                    elapsed_ms = (
                                        now_y - (pace_t0 or now_y)
                                    ) * 1000.0
                                    target_ms = (
                                        elapsed_ms
                                        + pace_cadence_ms
                                        - pace_credit_ms
                                    )
                                    deficit_ms = (
                                        target_ms - (pace_out_ms + base_ms)
                                    )
                                    if (
                                        deficit_ms > 0.0
                                        and chunk_seq
                                        and not tail_aborted
                                    ):
                                        need = int(
                                            math.ceil(
                                                deficit_ms / win_ms - 1e-6
                                            )
                                        )
                                        rebuilt = bytearray()
                                        for wbytes, kept in chunk_seq:
                                            if kept:
                                                rebuilt.extend(wbytes)
                                            elif need > 0:
                                                rebuilt.extend(wbytes)
                                                need -= 1
                                        out = rebuilt
                                    pace_out_ms += len(out) * 500.0 / sr
                                    pkt_y = bytes(out)
                                    if pkt_y and len(pkt_y) >= 2:
                                        last_real_sample = struct.unpack_from("<h", pkt_y, len(pkt_y) - 2)[0]
                                    yield pkt_y
                            else:
                                pkt_y = bytes(out)
                                if pkt_y and len(pkt_y) >= 2:
                                    last_real_sample = struct.unpack_from("<h", pkt_y, len(pkt_y) - 2)[0]
                                yield pkt_y
                        if tail_aborted:
                            break
                        if trimming and not confirm_onset and lead_ms >= abort_ms:
                            break
                    if (trial and trial.clean and attempt + 1 < trial.variants
                            and trimming and quiet_only and not rem and not emitted
                            and not failed_error and not tail_aborted and lead_ms >= 100):
                        if lead_ms >= abort_ms:
                            silent = await hint42.stopped(loop, sock, buf)
                        else:
                            silent = eos
                    if trial and self._hint42 is not hints:
                        raise asyncio.CancelledError
                    if not trimming and emitted and not tail_aborted:
                        if held_sil:
                            yield bytes(held_sil)
                            held_sil.clear()
                        if rem:
                            yield bytes(rem)
                            rem.clear()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    failed_error = ("transport_" + type(exc).__name__) if completion else repr(exc)
                    if self._trace:
                        self._trc(
                            "tts_attempt_error", attempt=attempt, error=repr(exc)
                        )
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
                if emitted:
                    if completion:
                        if tail_aborted:
                            failed_error = "silence_stall"
                        # Once PCM has escaped, retrying would repeat a prefix.
                        tail_aborted = tail_aborted or bool(failed_error)
                    meta["failed"] = False
                    meta["tail_cut"] = bool(tail_aborted)
                    meta["tts_text"] = tts_text
                    if trial and not meta.get("late_onset_retry"):
                        trial.finish(meta, attempt, eos and confirmed and not tail_aborted and not failed_error)
                    if failed_error:
                        meta["error"] = failed_error
                    if tail_aborted:
                        print(
                            "[gw-tts] tail-cut clause=%d attempt=%d/%d text=%r"
                            % (
                                clause_idx,
                                attempt + 1,
                                len(candidates),
                                tts_text,
                            ),
                            flush=True,
                        )
                    pad_ms = (
                        pad_latin_ms
                        if re.search(r"[A-Za-z]", str(clause))
                        else pad_base_ms
                    )
                    if pad_ms > 0.0 and not failed_error and not tail_aborted:
                        nbytes = int(round(pad_ms / 1000.0 * sr)) * 2
                        if nbytes > 0:
                            meta["tail_pad_ms"] = round(nbytes * 500.0 / sr, 1)
                            pad_pkt = (
                                self._pcm_ramp_from_sample(last_real_sample, nbytes, fade_n)
                                if fade_n > 0 and last_real_sample != 0
                                else b"\x00" * nbytes
                            )
                            yield pad_pkt
                    return
                if trial:
                    trial.failed(
                        attempt,
                        (silent or failed_error == "worker_stop")
                        and failed_error in (None, "worker_stop"),
                    )
                if attempt_active > 0 and not emitted:
                    first_act = attempt_first_act_ms if attempt_first_act_ms is not None else 1e9
                    if (attempt_active > best_late_score
                            or (attempt_active == best_late_score and first_act < best_late_lead)):
                        best_late_text = tts_text
                        best_late_score = attempt_active
                        best_late_lead = first_act
                # Every branch that emitted PCM already returned above. A failed
                # transport, incomplete worker, or stalled tail rules out this
                # extension even if subsequent candidates had no onset.
                # A worker Q1ST before any emission is the no-onset silence stop
                # (same class as a gateway no-onset abort), so keep late retry.
                if (failed_error and failed_error != "worker_stop") or tail_aborted or not checked_windows:
                    late_retry = False
                if late_retry and attempt == len(candidates) - 1:
                    # Deliver pending cancellation before opening another socket,
                    # including on Python versions without Task.cancelling().
                    await asyncio.sleep(0)
                    late_retry = self._tts_retry_current(epoch, owner)
                if late_retry and attempt == len(candidates) - 1:
                    late_retry = False
                    abort_ms = 880.0  # also passed to the worker in stop_silence_v1
                    candidates.append(best_late_text or candidates[0])
                    meta["candidates"] = list(candidates)
                    meta["late_onset_retry"] = True
                    print("[gw-tts] late-retry clause=%d adopted=%d budget_ms=880 text=%r"
                          % (clause_idx, int(owner is not None), candidates[-1]), flush=True)
                if attempt < len(candidates) - 1:
                    print(
                        "[gw-tts] retry clause=%d attempt=%d/%d text=%r "
                        "(no speech onset)"
                        % (
                            clause_idx,
                            attempt + 1,
                            len(candidates),
                            tts_text,
                        ),
                        flush=True,
                    )
                    continue
                meta["failed"] = True
                meta["error"] = failed_error or "no_speech_onset"
                meta["tts_text"] = tts_text
                print(
                    "[gw-tts] FAILED clause=%d attempts=%d text=%r (%s)"
                    % (clause_idx, len(candidates), tts_text, meta["error"]),
                    flush=True,
                )
                return
        finally:
            if counted and callable(dec):
                dec()

    async def _tts_stream_clause(
        self,
        clause: str,
        epoch: int,
        clause_idx: int,
        meta: Optional[Dict[str, Any]] = None,
        *, owner: Optional[SpecTurn] = None, first_audio: bool = False,
    ):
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
        - TTS_ROBUST_STREAM=1: use the robust streaming path below (canonical
          candidates, no silent fallback, bounded gap cap and failure telemetry).
        """
        if os.environ.get("TTS_ROBUST_STREAM", "0") == "1":
            stream = self._tts_stream_clause_robust(
                clause, epoch, clause_idx, meta=meta, owner=owner,
                first_audio=first_audio,
            )
            try:
                async for pcm in stream:
                    yield pcm
            finally:
                # Release the worker socket and inflight count on barge-in,
                # before the next request waits for the serial worker.
                await stream.aclose()
            return
        loop = asyncio.get_running_loop()
        t_gen = time.perf_counter()
        host, port = self._tts_stream_host, self._tts_stream_port
        sr = int(getattr(self, "tts_stream_sr", 24000) or 24000)
        retry_silent = os.environ.get("TTS_RETRY_SILENT", "0") == "1"
        # Default OFF: after a clause has already emitted audible PCM, a
        # tail-silence abort on a non-final punctuation candidate falls through
        # to the retry path and yields the same prefix a second time.  When ON,
        # never retry a candidate that already emitted audio (accept the cut).
        no_dup_prefix = os.environ.get("TTS_RETRY_NO_DUP_PREFIX", "0") == "1"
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
                if emitted and (
                    no_dup_prefix or not (tail_aborted and not last_attempt)
                ):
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
        self.history = self._trim_history_copy(self.history, budget_chars)

    async def _run_llm_and_tts(
        self,
        user_text: str,
        epoch: int,
        t_turn_end: float,
        asr_ms: float,
        asr_wait_ms: float = 0.0,
        spec_fields: Optional[Dict[str, Any]] = None,
        *, barge_ack: Optional[Tuple[str, str]] = None,
    ) -> None:
        # A failed turn must not trim or append to the committed conversation.
        pending_history = self._trim_history_copy(
            [*self.history, {"role": "user", "content": user_text}]
        )
        self._playout_est.reset()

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
        llm_done = False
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

        route = getattr(self, "_no_tool", None)
        local = barge_ack or (route(user_text) if route else None)
        calc = getattr(self, "_calc", None)
        calculation = calc(user_text) if calc and not local else None
        local = local or calculation
        source = {}
        if local:
            # llm_delta / llm_final are the existing UI text envelopes. Do not
            # synthesize model SSE, usage, TTFT, or successful tool execution.
            source = dict(llm_generated=False, tool_executed=False)
            if barge_ack:
                source.update(reply_source="local_barge", barge_action=local[0])
            elif calculation:
                source.update(reply_source="local_calculation", calculation_op=calculation[0])
            else:
                source.update(reply_source="local_no_tool", unavailable_action=local[0])
            metrics.update(source)

        stop_consumer = False
        pending_hints = []

        async def tts_consumer() -> None:
            clause_idx = 0
            while True:
                clause = await clause_q.get()
                if stop_consumer or clause is None or epoch != self.epoch:
                    break
                if clause_idx == 0:
                    # Real measured boundary: LLM start -> first speakable clause.
                    metrics["first_clause_ready_ms"] = round(
                        (time.perf_counter() - t_turn_end) * 1000.0, 2
                    )
                    # Off the critical path: don't wait for the state WS frame
                    # before opening the TTS stream / sending the request.
                    self._set_state_nowait("speaking")
                robust_mode = os.environ.get("TTS_ROBUST_STREAM", "0") == "1"
                clause_meta: Dict[str, Any] = hint42.Meta()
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
                if stop_consumer or epoch != self.epoch:
                    break
                t_tts0 = time.perf_counter()
                held = False
                if not local and (not self._llm_stop_only_first or clause_idx == 0):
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
                        awaiting_audio = metrics["ttfa_ms"] is None
                        pcm_gen = self._tts_stream_clause(
                            clause,
                            epoch,
                            clause_idx,
                            meta=clause_meta if robust_mode else None,
                            first_audio=awaiting_audio,
                        )
                        if (
                            self._edge_tts_prebuffer_ms > 0.0
                            or self._edge_tts_jitter_target_ms > 0.0
                        ) and awaiting_audio:
                            pcm_gen = self._edge_prebuffer_pcm(pcm_gen, sr, clause_meta)
                        try:
                            async for pcm in pcm_gen:
                                if stop_consumer:
                                    return
                                if epoch != self.epoch:
                                    break
                                first_pcm = first_ms is None
                                if first_pcm:
                                    out_ts = time.perf_counter()
                                    first_ts = clause_meta.get("prebuffer_start_ts", out_ts)
                                    first_ms = (first_ts - t_tts0) * 1000.0
                                    if held and not hold_whole:
                                        self._resume_llm()
                                        held = False
                                    if awaiting_audio:
                                        metrics["tts_first_ms"] = round(first_ms, 2)
                                        metrics["tts_prebuffer_ms"] = round((out_ts - first_ts) * 1000.0, 2)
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
                                # Give TTS a head start, then let the LLM prepare
                                # the following phrase before the current one ends.
                                if (held and self._resume_audio_ms and self._llm_paused
                                        and sum(map(len, audio_parts)) * 500 >= sr * self._resume_audio_ms):
                                    self._resume_llm()
                                    held = False
                                if hold_whole and self._llm_paused:
                                    self._refresh_llm_watchdog()
                                # Audio first, metrics/log second: the client
                                # gets the first PCM without waiting for a JSON
                                # serialization/WS frame ahead of it.
                                sent = await self.send_audio(pcm, sr, epoch, clause_idx)
                                if sent is False:
                                    raise ConnectionError("local audio write failed" if local else "audio write failed")
                                if first_pcm and awaiting_audio:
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
                                        "llm_ttft=%s first_clause_ready=%.1f "
                                        "tts_first=%.1f | clause=%r"
                                        % (
                                            metrics["ttfa_ms"],
                                            metrics.get("asr_wait_ms") or 0.0,
                                            asr_ms,
                                            "local" if local else "%.1f" % (metrics["llm_ttft_ms"] or 0.0),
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
                        if stop_consumer:
                            return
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
                        if first_ms is None and not (
                            robust_mode and clause_meta.get("failed")
                        ):
                            raise RuntimeError("tts stream produced no audio")
                    else:
                        self._tts_inc()
                        try:
                            tts_resp = await self._client.post(
                                f"{self.tts_url}/synthesize",
                                json={"text": self._tts_clause_text(clause), "text_lang": "zh", "format": "pcm"},
                            )
                            tts_resp.raise_for_status()
                            if stop_consumer or epoch != self.epoch:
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
                            if local and not audio_bytes:
                                raise RuntimeError("local reply TTS produced no audio")
                            sent = await self.send_audio(audio_bytes, sr, epoch, clause_idx)
                            if sent is False:
                                raise ConnectionError("local audio write failed" if local else "audio write failed")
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

                clause_payload = {
                    "type": "tts_clause",
                    "epoch": epoch,
                    "clause_idx": clause_idx,
                    "text": clause,
                    "tts_ms": round(tts_ms, 2),
                    "sample_rate": sr,
                    "audio_ms": round(len(audio_bytes) / 2.0 / sr * 1000.0, 1),
                }
                if robust_mode:
                    failed = bool(clause_meta.get("failed"))
                    speech_ms = self._tts_pcm_active_ms(
                        audio_bytes,
                        sr,
                        float(os.environ.get("TTS_TRIM_THRESHOLD", "0.010")),
                    )
                    clause_payload.update(hint42.fields(clause_meta))
                    clause_payload["failed"] = failed
                    clause_payload["speech_ms"] = round(speech_ms, 1)
                    clause_payload["attempts"] = int(clause_meta.get("attempts") or 0)
                    clause_payload["tail_cut"] = bool(clause_meta.get("tail_cut"))
                    if clause_meta.get("tail_pad_ms"):
                        clause_payload["tail_pad_ms"] = clause_meta["tail_pad_ms"]
                    if failed:
                        clause_payload["error"] = (
                            clause_meta.get("error") or "no_speech_onset"
                        )
                        metrics["tts_failed_clauses"] = (
                            int(metrics.get("tts_failed_clauses") or 0) + 1
                        )
                    if clause_meta.get("tail_cut"):
                        if clause_meta.get("error"):
                            clause_payload["error"] = clause_meta["error"]
                        metrics["tts_tail_cuts_clauses"] = (
                            int(metrics.get("tts_tail_cuts_clauses") or 0) + 1
                        )
                await self.send_json(clause_payload)
                hint42.stage(pending_hints, clause_meta.pending)
                clause_idx += 1
                metrics["clauses"] = clause_idx

        async def generate_model_reply() -> None:
            nonlocal llm_done
            payload = {
                "messages": _request_view(pending_history),
                **kv_request,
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
                    messages=len(pending_history),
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
                        if self._use_kv and not isinstance(metrics.get("llm_usage"), dict):
                            raise RuntimeError("LLM stream ended before KV usage")
                        llm_done = True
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
                else:
                    # A clean EOF may follow a server abort. Do not publish
                    # the incomplete answer as a committed conversation turn.
                    raise RuntimeError("LLM stream ended before [DONE]")

        committed = False
        # Reserve the same transaction key even for a local reply. The server
        # cannot have its tokens, so invalidate that key on every local exit.
        kv_request = self._kv_request()
        tts_task = asyncio.create_task(tts_consumer())
        try:
            if local:
                if not self._audio_history_current(epoch, kv_request):
                    return
                reply = local[1]
                assistant_chunks.append(reply)
                # One complete short sentence, sent through the usual TTS worker.
                await clause_q.put(reply)
                await self.send_json({"type": "llm_delta", "epoch": epoch,
                                      "delta": reply, **source})
            else:
                await generate_model_reply()

            rem = splitter.flush()
            if rem and epoch == self.epoch:
                await clause_q.put(rem)
            await clause_q.put(None)
            await tts_task

            full_reply = "".join(assistant_chunks).strip()
            if full_reply and epoch == self.epoch:
                if local and not self._audio_history_current(epoch, kv_request):
                    return
                retain_user = False
                if (local or os.environ.get("TTS_COMPLETION_V1") == "1") and (
                    metrics.get("tts_failed_clauses") or metrics.get("tts_tail_cuts_clauses")
                    or (getattr(self, "tts_stream_addr", None) and not metrics["clauses"])
                ):
                    if os.environ.get("TTS_HISTORY_AUDIO_NOTICE") == "1":
                        if (not (local or llm_done) or not user_text.strip() or not pending_history
                                or pending_history[-1] != {"role": "user", "content": user_text}
                                or not self._audio_history_current(epoch, kv_request)):
                            return
                        retain_user = True
                        metrics["history_status"] = "user_with_audio_notice"
                    else:
                        metrics["history_uncommitted"] = True
                await self.send_json(
                    {"type": "llm_final", "epoch": epoch, "text": full_reply, "metrics": metrics, **source}
                )
                if retain_user:
                    # Cancellation, reset, a new turn or a failed send must not
                    # publish a stale user message. No await across the commit.
                    if not self._audio_history_current(epoch, kv_request):
                        return
                    self._record_audio_notice(pending_history, kv_request)
                elif not metrics.get("history_uncommitted"):
                    if ((local or os.environ.get("TTS_HISTORY_AUDIO_NOTICE") == "1")
                            and not self._audio_history_current(epoch, kv_request)):
                        return
                    self.history = self._trim_history_copy(
                        [*pending_history, {"role": "assistant", "content": full_reply}]
                    )
                    if local:
                        self._abort_kv_request(kv_request)
                    committed = True
                    hint42.publish(self, pending_hints, epoch)
            if epoch == self.epoch:
                await self._set_state("idle")
            self._emit_metrics_jsonl(metrics)
        except asyncio.CancelledError:
            raise
        finally:
            if not committed:
                self._abort_kv_request(kv_request)
            # Always reap tts_consumer, including on LLM HTTP/SSE errors and
            # other exceptions; otherwise it stays blocked on clause_q.get()
            # forever and leaks one task per failed turn.
            if not tts_task.done():
                if (os.environ.get("TTS_COMPLETION_V1") == "1"
                        and os.environ.get("TTS_HISTORY_AUDIO_NOTICE") == "1"):
                    # A completed socket wait can win against task cancellation
                    # on older asyncio. Block late PCM and queued clauses, and
                    # let the consumer exit even if no SSE [DONE] was read.
                    stop_consumer = True
                    clause_q.put_nowait(None)
                tts_task.cancel()
            try:
                await tts_task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
            finally:
                # The only queued item after the last clause may be None.
                # Direct text turns lack the outer audio-turn resume guard.
                self._resume_llm()
