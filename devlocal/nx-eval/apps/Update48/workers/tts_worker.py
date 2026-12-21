from __future__ import annotations

import abc
import asyncio
import io
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, Optional

import numpy as np
import torch
import torchaudio
try:
    import torchcodec
except ImportError:
    import soundfile as _sf
    def _sf_load(uri, *args, **kwargs):
        data, sr = _sf.read(str(uri), dtype="float32", always_2d=True)
        return torch.from_numpy(data.T.copy()), sr
    torchaudio.load = _sf_load
import soundfile as sf
from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel


class BaseTtsEngine(abc.ABC):
    @abc.abstractmethod
    def load(self) -> None: ...

    @abc.abstractmethod
    def synthesize(self, text: str, text_lang: str = "zh") -> Dict[str, Any]: ...


class GptSovitsV5ApxInfEngine(BaseTtsEngine):
    def __init__(
        self,
        model_dir: str,
        frontend_dir: str,
        ref_audio: str,
        prompt_text: str,
        prompt_lang: str,
        gsv_python_root: str,
    ) -> None:
        self.model_dir = model_dir
        self.frontend_dir = frontend_dir
        self.ref_audio = ref_audio
        self.prompt_text = prompt_text
        self.prompt_lang = prompt_lang
        self.gsv_python_root = gsv_python_root
        self.policy = None

    def load(self) -> None:
        if self.gsv_python_root and self.gsv_python_root not in sys.path:
            sys.path.insert(0, self.gsv_python_root)
        from apxinf.policies.impls.gpt_sovits import GptSovitsPolicy

        t0 = time.perf_counter()
        self.policy = GptSovitsPolicy.from_pretrained(
            self.model_dir,
            device="cuda:0",
            precision="auto",
            frontend_root=self.frontend_dir,
            language=self.prompt_lang,
        )
        if not torch.cuda.is_available():
            self.policy._frontend_device = torch.device("cpu")
        # Warmup once so reference prompt cache & CUDA graphs/cuDNN settle
        _ = self.policy.infer(
            {
                "text": "你好，我是你的语音助手。",
                "reference_text": self.prompt_text,
                "reference_audio": self.ref_audio,
                "seed": 42,
                "sample_steps": 2,
                "fragment_interval": 0.0,
            }
        )
        print(
            f"[apxinf-tts] GptSovitsV5ApxInfEngine loaded & warmed in {time.perf_counter() - t0:.2f}s",
            flush=True,
        )

    def synthesize(self, text: str, text_lang: str = "zh") -> Dict[str, Any]:
        assert self.policy is not None
        t0 = time.perf_counter()
        out = self.policy.infer(
            {
                "text": text,
                "reference_text": self.prompt_text,
                "reference_audio": self.ref_audio,
                "seed": 42,
                "sample_steps": 2,
                "fragment_interval": 0.0,
            }
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        n = int(out["valid_length"])
        sr = int(out["sample_rate"])
        pcm = np.asarray(out["samples"], dtype=np.float32)[:n]
        if pcm.ndim > 1:
            pcm = pcm.squeeze()
        pcm = np.clip(pcm, -1.0, 1.0)
        pcm_s16 = (pcm * 32767.0).astype(np.int16)
        audio_dur_ms = (len(pcm_s16) / sr) * 1000.0 if sr > 0 else 0.0
        return {
            "pcm_s16le": pcm_s16.tobytes(),
            "sample_rate": sr,
            "tts_ms": round(elapsed_ms, 2),
            "audio_dur_ms": round(audio_dur_ms, 2),
            "engine": "gpt-sovits-v5-apxinf",
        }


class Qwen3TtsEngine(BaseTtsEngine):
    """Native ApxInf Qwen3-TTS-12Hz-1.7B talker (`cuda_qwen3_tts`).

    Whole-clause synthesis for the `synthesize()` endpoint. The latency-critical
    first clause goes through `qwen3_tts_server.py` (port 8104) instead, which
    streams PCM as the talker generates.
    """

    def __init__(self, model_dir: str, lib_dir: Optional[str] = None) -> None:
        self.model_dir = model_dir
        self.lib_dir = lib_dir or os.environ.get("QWEN3_TTS_LIB_DIR", "/tmp/q3t")
        self.max_seconds = float(os.environ.get("QWEN3_TTS_MAX_SECONDS", "20.0"))
        self.runner = None
        self.sample_rate = 24000

    def load(self) -> None:
        if self.lib_dir and self.lib_dir not in sys.path:
            sys.path.insert(0, self.lib_dir)
        import apxinf_py

        t0 = time.perf_counter()
        self.runner = apxinf_py.SpeechRunner.from_pretrained(
            self.model_dir, device="cuda:0", model_name="cuda_qwen3_tts"
        )
        # Resident weights + captured graphs + decoder DRAM.
        self.runner.speak("你好，我是你的语音助手。", max_seconds=self.max_seconds)
        self.sample_rate = int(self.runner.sample_rate)
        print(
            f"[apxinf-tts] Qwen3TtsEngine loaded & warmed in {time.perf_counter() - t0:.2f}s sr={self.sample_rate}",
            flush=True,
        )

    def synthesize(self, text: str, text_lang: str = "zh") -> Dict[str, Any]:
        assert self.runner is not None
        t0 = time.perf_counter()
        out = self.runner.speak(text, max_seconds=self.max_seconds)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        sr = int(out["sample_rate"])
        pcm = np.asarray(out["samples"], dtype=np.float32).squeeze()
        pcm_s16 = (np.clip(pcm, -1.0, 1.0) * 32767.0).astype(np.int16)
        audio_dur_ms = (len(pcm_s16) / sr) * 1000.0 if sr > 0 else 0.0
        return {
            "pcm_s16le": pcm_s16.tobytes(),
            "sample_rate": sr,
            "tts_ms": round(elapsed_ms, 2),
            "audio_dur_ms": round(audio_dur_ms, 2),
            "engine": "qwen3-tts-1.7b-cuda",
        }


def build_engine() -> BaseTtsEngine:
    kind = os.environ.get("TTS_ENGINE", "gpt_sovits_v5").lower()
    if kind == "gpt_sovits_v5":
        return GptSovitsV5ApxInfEngine(
            model_dir=os.environ.get(
                "GSV_MODEL_DIR",
                "/home/wwxq/Projects/users/wangchaofan/ApxInf/devlocal/gpt-sovits-v5-thor/models/gpt-sovits-v5-fp16",
            ),
            frontend_dir=os.environ.get(
                "GSV_FRONTEND_DIR",
                "/home/wwxq/Projects/users/wangchaofan/ApxInf/devlocal/gpt-sovits-v5-thor/frontend",
            ),
            ref_audio=os.environ.get(
                "GSV_REF_AUDIO",
                "/home/wwxq/Projects/users/wangchaofan/ApxInf/devlocal/gpt-sovits-v5-thor/refs/F02-自然流男.wav",
            ),
            prompt_text=os.environ.get(
                "GSV_PROMPT_TEXT",
                "其实不用那么复杂，我就用这个免费的剪辑软件，跟着视频教程学了两天就能上手了。",
            ),
            prompt_lang=os.environ.get("GSV_PROMPT_LANG", "zh"),
            gsv_python_root=os.environ.get(
                "GSV_PY_ROOT",
                "/home/wwxq/Projects/users/wangchaofan/ApxInf/python/apxinf",
            ),
        )
    if kind == "qwen3_tts":
        return Qwen3TtsEngine(
            model_dir=os.environ.get(
                "QWEN3_TTS_MODEL_DIR",
                "/home/wwxq/Projects/users/wangchaofan/qwen3-tts/models/Qwen3-TTS-12Hz-1.7B-Base",
            ),
            lib_dir=os.environ.get("QWEN3_TTS_LIB_DIR", "/tmp/q3t"),
        )
    raise ValueError(f"Unknown TTS_ENGINE={kind}")


app = FastAPI(title="apxinf-tts-worker")
ENGINE: Optional[BaseTtsEngine] = None

# The ApxInf SpeechRunner is a PyO3 `unsendable` object: it may only be touched
# from the thread that created it. A single-worker pool pins load() and every
# synthesize() to one thread and keeps the 1-2 s synthesis off the event loop.
_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tts")


class SynthesizeReq(BaseModel):
    text: str
    text_lang: str = "zh"
    format: str = "pcm"


@app.on_event("startup")
def _startup() -> None:
    global ENGINE

    def _load() -> None:
        global ENGINE
        ENGINE = build_engine()
        ENGINE.load()

    _EXECUTOR.submit(_load).result()


@app.get("/health")
def health() -> Dict[str, Any]:
    return {
        "status": "ok" if ENGINE is not None else "loading",
        "engine": os.environ.get("TTS_ENGINE", "gpt_sovits_v5"),
    }


@app.post("/synthesize")
async def synthesize(req: SynthesizeReq) -> Response:
    if ENGINE is None:
        raise HTTPException(status_code=503, detail="engine not ready")
    text = req.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="empty text")
    loop = asyncio.get_running_loop()
    res = await loop.run_in_executor(
        _EXECUTOR, lambda: ENGINE.synthesize(text, text_lang=req.text_lang)
    )
    sr = res["sample_rate"]
    pcm_bytes = res["pcm_s16le"]
    if req.format == "wav":
        buf = io.BytesIO()
        arr = np.frombuffer(pcm_bytes, dtype=np.int16)
        sf.write(buf, arr, sr, format="WAV", subtype="PCM_16")
        payload = buf.getvalue()
        media_type = "audio/wav"
    else:
        payload = pcm_bytes
        media_type = "application/octet-stream"

    return Response(
        content=payload,
        media_type=media_type,
        headers={
            "X-Sample-Rate": str(sr),
            "X-TTS-Ms": str(res["tts_ms"]),
            "X-Audio-Dur-Ms": str(res["audio_dur_ms"]),
            "X-Engine": str(res["engine"]),
        },
    )


if __name__ == "__main__":
    import uvicorn

    host = os.environ.get("TTS_HOST", "127.0.0.1")
    port = int(os.environ.get("TTS_PORT", "8103"))
    uvicorn.run(app, host=host, port=port, log_level="info")
