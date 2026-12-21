from __future__ import annotations

import abc
import base64
import io
import os
import sys
import time
from typing import Any, Dict, Optional

import numpy as np
import soundfile as sf
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel


class BaseAsrEngine(abc.ABC):
    name: str = "unknown"

    @abc.abstractmethod
    def load(self) -> None: ...

    @abc.abstractmethod
    def transcribe(self, audio_f32: np.ndarray, sample_rate: int = 16000) -> Dict[str, Any]: ...


class WhisperApxInfEngine(BaseAsrEngine):
    def __init__(
        self,
        model_dir: str,
        tokenizer_dir: str,
        whisper_py_root: str,
        whisper_so_dir: str,
    ) -> None:
        self.model_dir = model_dir
        self.tokenizer_dir = tokenizer_dir
        self.whisper_py_root = whisper_py_root
        self.whisper_so_dir = whisper_so_dir
        self.policy = None
        self.name = "whisper-large-v3-turbo-apxinf"

    def load(self) -> None:
        for p in (self.whisper_so_dir, self.whisper_py_root):
            if p and p not in sys.path:
                sys.path.insert(0, p)
        from apxinf.policies.impls.whisper import WhisperPolicy

        t0 = time.perf_counter()
        self.policy = WhisperPolicy.from_pretrained(
            self.model_dir,
            tokenizer_dir=self.tokenizer_dir,
        )
        dummy = np.zeros(16000, dtype=np.float32)
        _ = self.policy.transcribe(dummy)
        print(
            f"[apxinf-asr] WhisperApxInfEngine loaded & warmed in {time.perf_counter() - t0:.2f}s",
            flush=True,
        )

    def transcribe(self, audio_f32: np.ndarray, sample_rate: int = 16000) -> Dict[str, Any]:
        assert self.policy is not None
        if sample_rate != 16000:
            raise ValueError(f"expected 16000 Hz, got {sample_rate}")
        t0 = time.perf_counter()
        res = self.policy.transcribe(audio_f32)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "text": (res.get("text") or "").strip(),
            "valid_tokens": res.get("valid_tokens", 0),
            "stopped_reason": res.get("stopped_reason", ""),
            "asr_ms": round(elapsed_ms, 2),
            "engine": self.name,
        }


class Qwen3AsrEngine(BaseAsrEngine):
    """Qwen3-ASR-1.7B through the native ApxInf runtime (`apxinf_py.AsrRunner`).

    The runtime owns the whole acoustic path (log-mel, encoder, prompt build and
    decoding); the Python policy only decodes token ids, so `transformers` is
    needed just for the tokenizer.
    """

    def __init__(
        self,
        model_dir: str,
        py_root: str,
        so_dir: str,
        language: str = "Chinese",
        tokenizer_dir: str = "",
    ) -> None:
        self.model_dir = model_dir
        self.tokenizer_dir = tokenizer_dir
        self.py_root = py_root
        self.so_dir = so_dir
        self.language = language
        self.policy = None
        self.name = "qwen3-asr-1.7b-apxinf"

    def load(self) -> None:
        for p in (self.so_dir, self.py_root):
            if p and p not in sys.path:
                sys.path.insert(0, p)
        from apxinf.policies.impls.qwen3_asr import Qwen3AsrPolicy

        t0 = time.perf_counter()
        self.policy = Qwen3AsrPolicy.from_pretrained(
            self.model_dir,
            language=self.language,
            tokenizer_dir=self.tokenizer_dir or None,
        )
        dummy = np.zeros(16000, dtype=np.float32)
        _ = self.policy.transcribe(dummy)
        print(
            f"[apxinf-asr] Qwen3AsrEngine loaded & warmed in {time.perf_counter() - t0:.2f}s",
            flush=True,
        )

    def transcribe(self, audio_f32: np.ndarray, sample_rate: int = 16000) -> Dict[str, Any]:
        assert self.policy is not None
        if sample_rate != 16000:
            raise ValueError(f"expected 16000 Hz, got {sample_rate}")
        values = np.asarray(audio_f32, dtype=np.float32).reshape(-1)
        t0 = time.perf_counter()
        res = self.policy.transcribe(values)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "text": (res.get("text") or "").strip(),
            "valid_tokens": res.get("valid_tokens", 0),
            "stopped_reason": res.get("stopped_reason", ""),
            "asr_ms": round(elapsed_ms, 2),
            "engine": self.name,
        }


def build_engine() -> BaseAsrEngine:
    kind = os.environ.get("ASR_ENGINE", "whisper").lower()
    if kind == "whisper":
        return WhisperApxInfEngine(
            model_dir=os.environ.get(
                "WHISPER_MODEL_DIR",
                "/home/wwxq/Projects/users/wangchaofan/models/whisper-large-v3-turbo/41f01f3fe87f28c78e2fbf8b568835947dd65ed9-apxinf",
            ),
            tokenizer_dir=os.environ.get(
                "WHISPER_TOKENIZER_DIR",
                "/home/wwxq/Projects/users/wangchaofan/models/whisper-large-v3-turbo/41f01f3fe87f28c78e2fbf8b568835947dd65ed9",
            ),
            whisper_py_root=os.environ.get(
                "WHISPER_PY_ROOT",
                "/home/wwxq/users/wangchaofan/apxinf-whisper/python/apxinf",
            ),
            whisper_so_dir=os.environ.get(
                "WHISPER_SO_DIR",
                "/home/wwxq/users/wangchaofan/apxinf-whisper/devlocal/whisper/results/r39-build-thor1-0104/so",
            ),
        )
    if kind == "qwen3_asr":
        return Qwen3AsrEngine(
            model_dir=os.environ.get(
                "APXINF_ASR_MODEL_DIR",
                os.environ.get(
                    "QWEN3_ASR_MODEL_DIR",
                    "/home/wwxq/Projects/users/wangchaofan/models/Qwen3-ASR-1.7B-apxinf",
                ),
            ),
            py_root=os.environ.get(
                "QWEN3_ASR_PY_ROOT",
                "/home/wwxq/Projects/users/wangchaofan/apxinf-asr-thor/pr219-sota/python/apxinf",
            ),
            so_dir=os.environ.get(
                "QWEN3_ASR_SO_DIR",
                "/home/wwxq/Projects/users/wangchaofan/apxinf-asr-thor/pr219-sota/target/release",
            ),
            language=os.environ.get("QWEN3_ASR_LANGUAGE", "Chinese"),
            tokenizer_dir=os.environ.get("QWEN3_ASR_TOKENIZER_DIR", ""),
        )
    raise ValueError(f"Unknown ASR_ENGINE={kind}")


app = FastAPI(title="apxinf-asr-worker")
ENGINE: Optional[BaseAsrEngine] = None


class TranscribeReq(BaseModel):
    pcm_s16le_b64: Optional[str] = None
    wav_b64: Optional[str] = None
    sample_rate: int = 16000


@app.on_event("startup")
def _startup() -> None:
    global ENGINE
    ENGINE = build_engine()
    ENGINE.load()


@app.get("/health")
def health() -> Dict[str, Any]:
    return {"status": "ok", "engine": os.environ.get("ASR_ENGINE", "whisper")}



# Monotonic timestamps share one host clock with the gateway. No arbitrary headers.
_A30 = os.getenv("ASR_REQUEST_TRACE30") == "1"


def _a30_engine(request, audio, sr, received):
    import json
    import re
    try:
        rid = request.headers.get("x-apx-asr30", "")
        valid = bool(re.fullmatch(r"[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}", rid))
    except Exception:
        valid = False
    if not valid:
        return ENGINE.transcribe(audio, sample_rate=sr)
    ok = False
    start = time.monotonic_ns()
    try:
        result = ENGINE.transcribe(audio, sample_rate=sr)
        ok = True
        return result
    finally:
        try:
            end = time.monotonic_ns()
            row = dict(event="engine", rid=rid, received=received, start=start, t=end,
                       elapsed_ns=end-start, ok=ok, n=int(audio.size), rate=int(sr))
            print("[asr30] " + json.dumps(row, separators=(",", ":")), flush=True)
        except Exception:
            pass


@app.post("/transcribe")
# AsrRunner is thread-affine: it must stay on the event-loop thread that loaded it.
async def transcribe(req: TranscribeReq, request: Request = None) -> Dict[str, Any]:
    received = time.monotonic_ns() if _A30 else None
    if ENGINE is None:
        raise HTTPException(status_code=503, detail="engine not ready")
    if req.pcm_s16le_b64:
        raw = base64.b64decode(req.pcm_s16le_b64)
        audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        sr = req.sample_rate
    elif req.wav_b64:
        raw = base64.b64decode(req.wav_b64)
        audio, sr = sf.read(io.BytesIO(raw), dtype="float32")
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
    else:
        raise HTTPException(status_code=400, detail="provide pcm_s16le_b64 or wav_b64")

    if len(audio) < 1600:
        return {
            "text": "",
            "valid_tokens": 0,
            "stopped_reason": "too_short",
            "asr_ms": 0.0,
            "engine": ENGINE.name,
        }
    try:
        if _A30:
            return _a30_engine(request, audio, sr, received)
        return ENGINE.transcribe(audio, sample_rate=sr)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/transcribe_pcm")
# Raw-body variant of /transcribe: binary mono PCM in the request body skips
# JSON + base64 + pydantic parsing (~2-4 ms for 1-5 s clips). The legacy
# /transcribe JSON protocol stays unchanged for compatibility.
async def transcribe_pcm(
    request: Request,
    sample_rate: int = 16000,
    format: str = "f32le",
) -> Dict[str, Any]:
    if ENGINE is None:
        raise HTTPException(status_code=503, detail="engine not ready")
    received = time.monotonic_ns() if _A30 else None
    raw = await request.body()
    fmt = format.lower()
    if fmt == "f32le":
        audio = np.frombuffer(raw, dtype="<f4")
    elif fmt == "s16le":
        audio = np.frombuffer(raw, dtype="<i2").astype(np.float32) * (1.0 / 32768.0)
    else:
        raise HTTPException(status_code=400, detail="format must be f32le or s16le")
    if audio.size < 1600:
        return {
            "text": "",
            "valid_tokens": 0,
            "stopped_reason": "too_short",
            "asr_ms": 0.0,
            "engine": ENGINE.name,
        }
    try:
        if _A30:
            return _a30_engine(request, audio, sample_rate, received)
        return ENGINE.transcribe(audio, sample_rate=sample_rate)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


if __name__ == "__main__":
    import uvicorn

    host = os.environ.get("ASR_HOST", "127.0.0.1")
    port = int(os.environ.get("ASR_PORT", "8101"))
    uvicorn.run(app, host=host, port=port, log_level="info")
