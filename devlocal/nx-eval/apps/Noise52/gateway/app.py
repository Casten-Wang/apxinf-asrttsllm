from __future__ import annotations

import json
import os
import socket
from pathlib import Path
from typing import Any, Dict

import httpx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from session_orchestrator import VoiceSession
from turn_detector import TurnDetector


BASE_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = BASE_DIR / "web"
SMART_TURN_PATH = Path(
    os.environ.get("SMART_TURN_ONNX", str(BASE_DIR / "models" / "smart-turn-v3.2-cpu.onnx"))
)
ASR_URL = os.environ.get("ASR_URL", "http://127.0.0.1:8101")
LLM_URL = os.environ.get("LLM_URL", "http://127.0.0.1:8102")
TTS_URL = os.environ.get("TTS_URL", "http://127.0.0.1:8103")
TTS_STREAM_ADDR = os.environ.get("TTS_STREAM_ADDR", "").strip()

app = FastAPI(title="apxinf-voice-gateway")
if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.get("/")
async def index() -> Any:
    idx = WEB_DIR / "index.html"
    if idx.exists():
        return FileResponse(idx)
    return HTMLResponse("<h3>apxinf-voice gateway running</h3>")


@app.get("/health")
async def health() -> Dict[str, Any]:
    results: Dict[str, Any] = {"gateway": "ok", "smart_turn_exists": SMART_TURN_PATH.exists()}
    async with httpx.AsyncClient(timeout=2.0) as client:
        if TTS_STREAM_ADDR:
            host, port = TTS_STREAM_ADDR.rsplit(":", 1)
            try:
                sock = socket.create_connection((host, int(port)), timeout=2.0)
                sock.close()
                results["tts"] = {"status": "ok", "mode": "stream", "addr": TTS_STREAM_ADDR}
            except Exception as exc:
                results["tts"] = {"status": "down", "error": str(exc)}
            todo = [("asr", ASR_URL), ("llm", LLM_URL)]
        else:
            todo = [("asr", ASR_URL), ("llm", LLM_URL), ("tts", TTS_URL)]
        for name, url in todo:
            try:
                r = await client.get(f"{url}/health")
                results[name] = r.json() if r.status_code == 200 else {"status": r.status_code}
            except Exception as exc:
                results[name] = {"status": "down", "error": str(exc)}
    return results


@app.websocket("/ws/voice")
async def ws_voice(ws: WebSocket) -> None:
    await ws.accept()
    td = TurnDetector(str(SMART_TURN_PATH))
    session = VoiceSession(
        ws=ws,
        turn_detector=td,
        asr_url=ASR_URL,
        llm_url=LLM_URL,
        tts_url=TTS_URL,
    )
    await session.send_json({"type": "ready", "epoch": session.epoch})
    try:
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                if os.environ.get("EDGE_WS_GUARD", "0") == "1":
                    try:
                        await session.handle_pcm_chunk(msg["bytes"])
                    except Exception as exc:
                        print(f"[gw] edge_ws_guard pcm error: {exc!r}", flush=True)
                else:
                    await session.handle_pcm_chunk(msg["bytes"])
            elif msg.get("text") is not None:
                try:
                    data = json.loads(msg["text"])
                except json.JSONDecodeError:
                    continue
                if os.environ.get("EDGE_WS_GUARD", "0") == "1":
                    if not isinstance(data, dict):
                        print(
                            f"[gw] edge_ws_guard ignored non-dict JSON: {type(data).__name__}",
                            flush=True,
                        )
                        continue
                    try:
                        await session.handle_control(data)
                    except Exception as exc:
                        print(f"[gw] edge_ws_guard control error: {exc!r}", flush=True)
                else:
                    await session.handle_control(data)
    except WebSocketDisconnect:
        pass
    finally:
        await session.close()


if __name__ == "__main__":
    import uvicorn

    host = os.environ.get("RT_HOST", "0.0.0.0")
    port = int(os.environ.get("RT_PORT", "8100"))
    uvicorn.run(app, host=host, port=port, loop="uvloop", log_level="info")
