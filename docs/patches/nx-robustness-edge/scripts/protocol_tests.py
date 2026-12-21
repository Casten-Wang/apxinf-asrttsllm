#!/usr/bin/env python3
"""Protocol / session-robustness tests for the isolated NX gateway stack."""
from __future__ import annotations

import asyncio
import json
import os
import time
from typing import Any, Dict, List, Optional

import numpy as np
import websockets
from websockets.exceptions import ConnectionClosed

from edge_probe import probe_turn, load_pcm

FORBIDDEN_PORTS = {8100, 8101, 8102, 8103, 8104}


def _read_proc_status(pid: int) -> Dict[str, Any]:
    out: Dict[str, Any] = {"pid": pid, "alive": os.path.isdir(f"/proc/{pid}")}
    if not out["alive"]:
        return out
    try:
        with open(f"/proc/{pid}/status", "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.startswith("VmRSS:"):
                    out["rss_kb"] = int(line.split()[1])
                elif line.startswith("Threads:"):
                    out["threads"] = int(line.split()[1])
                elif line.startswith("VmSize:"):
                    out["vsize_kb"] = int(line.split()[1])
    except Exception as exc:
        out["status_err"] = repr(exc)
    try:
        out["fds"] = len(os.listdir(f"/proc/{pid}/fd"))
    except Exception:
        pass
    return out


def stack_stats(run_dir: str) -> Dict[str, Any]:
    st: Dict[str, Any] = {}
    for name in ("gateway", "asr", "tts", "llm"):
        pf = os.path.join(run_dir, f"{name}.pid")
        try:
            pid = int(open(pf).read().strip())
        except Exception:
            st[name] = {"pid": None, "alive": False}
            continue
        st[name] = _read_proc_status(pid)
    try:
        st["meminfo"] = {}
        with open("/proc/meminfo") as fh:
            for line in fh:
                k = line.split(":")[0]
                if k in ("MemAvailable", "MemFree", "SwapTotal", "SwapFree", "Cached"):
                    st["meminfo"][k] = int(line.split()[1])
        st["meminfo"]["SwapUsed"] = st["meminfo"].get("SwapTotal", 0) - st["meminfo"].get("SwapFree", 0)
    except Exception:
        pass
    return st


async def health_ok(timeout: float = 5.0) -> Dict[str, Any]:
    import urllib.request
    try:
        with urllib.request.urlopen("http://127.0.0.1:18400/health", timeout=timeout) as r:
            d = json.loads(r.read())
        ok = (
            d.get("gateway") == "ok"
            and (d.get("asr") or {}).get("status") == "ok"
            and (d.get("llm") or {}).get("status") == "ok"
            and (d.get("tts") or {}).get("status") == "ok"
        )
        return {"ok": bool(ok), "body": d}
    except Exception as exc:
        return {"ok": False, "error": repr(exc)}


async def open_ws(ws_url: str, timeout: float = 10.0):
    ws = await websockets.connect(ws_url, max_size=64 * 1024 * 1024, open_timeout=timeout,
                                  ping_interval=None)
    # wait ready
    deadline = time.time() + timeout
    ready = None
    while time.time() < deadline:
        msg = await asyncio.wait_for(ws.recv(), timeout=timeout)
        if isinstance(msg, str):
            try:
                d = json.loads(msg)
            except Exception:
                continue
            if d.get("type") == "ready":
                ready = d
                break
    if ready is None:
        raise RuntimeError("no ready message")
    return ws, ready


async def _alive_ping(ws) -> bool:
    try:
        await asyncio.wait_for(ws.ping(), timeout=6.0)
        return True
    except Exception:
        return False


async def _recovery_turn(ws: Optional[Any], ws_url: str, pcm: np.ndarray) -> Dict[str, Any]:
    ws2 = ws
    opened = False
    try:
        if ws2 is None:
            ws2, _ = await open_ws(ws_url)
            opened = True
        elif not await _alive_ping(ws2):
            try:
                await ws2.close()
            except Exception:
                pass
            ws2, _ = await open_ws(ws_url)
            opened = True
        rec = await probe_turn(
            ws2, pcm, chunk_samples=512, trailing_silence_ms=500.0,
            explicit_eos=True, timeout=40.0, expect_turn=True, save_pcm=False,
            label="recovery",
        )
        return {
            "ok": bool(rec.get("final_received") and rec.get("llm_text") and (rec.get("pcm_bytes") or 0) > 0 and not rec.get("error")),
            "error": rec.get("error"),
            "asr_text": rec.get("asr_text"),
            "client_ttfa_ms": rec.get("client_ttfa_ms"),
            "pcm_bytes": rec.get("pcm_bytes"),
            "final_received": rec.get("final_received"),
            "opened_new_conn": opened,
        }
    except Exception as exc:
        return {"ok": False, "error": f"recovery_exc:{exc!r}", "opened_new_conn": opened}


async def test_malformed_and_controls(ws_url: str, pcm: np.ndarray) -> Dict[str, Any]:
    res: Dict[str, Any] = {"name": "malformed_unknown_empty_controls"}
    ws, _ = await open_ws(ws_url)
    try:
        for txt in ["not json {", "{bad", "", "  ", "\x00bad"]:
            try:
                await ws.send(txt)
            except Exception as exc:
                res["send_error"] = repr(exc)
                break
        for obj in [{"type": "unknown_x", "v": 1}, {}, {"type": "end_of_speech"},
                    {"type": "reset"}]:
            await ws.send(json.dumps(obj))
            await asyncio.sleep(0.05)
        await ws.send(b"")  # zero-length binary frame
        await asyncio.sleep(0.3)
        res["alive_same_conn"] = await _alive_ping(ws)
        r = await _recovery_turn(ws if res["alive_same_conn"] else None, ws_url, pcm)
        res["recovery"] = r
        res["pass"] = bool(r.get("ok"))
    except Exception as exc:
        res["exception"] = repr(exc)
        res["pass"] = False
    finally:
        try:
            await ws.close()
        except Exception:
            pass
    return res


async def test_non_dict_json(ws_url: str, pcm: np.ndarray, raw: str) -> Dict[str, Any]:
    res: Dict[str, Any] = {"name": f"non_dict_json:{raw}", "raw": raw}
    ws, _ = await open_ws(ws_url)
    alive = False
    try:
        await ws.send(raw)
        await asyncio.sleep(0.4)
        alive = await _alive_ping(ws)
        res["alive_same_conn"] = alive
        r = await _recovery_turn(ws if alive else None, ws_url, pcm)
        res["recovery"] = r
        res["pass_with_guard"] = bool(alive and r.get("ok"))
        res["recovery_ok_after_reconnect"] = bool(r.get("ok"))
    except Exception as exc:
        res["exception"] = repr(exc)
        res["alive_same_conn"] = False
        try:
            r = await _recovery_turn(None, ws_url, pcm)
            res["recovery"] = r
            res["recovery_ok_after_reconnect"] = bool(r.get("ok"))
        except Exception as exc2:
            res["recovery_exception"] = repr(exc2)
    finally:
        try:
            await ws.close()
        except Exception:
            pass
    return res


async def test_wrong_type_text_turn(ws_url: str, pcm: np.ndarray, bad_text: Any) -> Dict[str, Any]:
    res: Dict[str, Any] = {"name": f"wrong_type_text_turn:{type(bad_text).__name__}", "bad_text": bad_text}
    ws, _ = await open_ws(ws_url)
    try:
        await ws.send(json.dumps({"type": "text_turn", "text": bad_text}))
        await asyncio.sleep(0.4)
        alive = await _alive_ping(ws)
        res["alive_same_conn"] = alive
        r = await _recovery_turn(ws if alive else None, ws_url, pcm)
        res["recovery"] = r
        res["pass_with_guard"] = bool(alive and r.get("ok"))
        res["recovery_ok_after_reconnect"] = bool(r.get("ok"))
    except Exception as exc:
        res["exception"] = repr(exc)
        res["alive_same_conn"] = False
        try:
            res["recovery"] = await _recovery_turn(None, ws_url, pcm)
            res["recovery_ok_after_reconnect"] = bool(res["recovery"].get("ok"))
        except Exception as exc2:
            res["recovery_exception"] = repr(exc2)
    finally:
        try:
            await ws.close()
        except Exception:
            pass
    return res


async def test_chunking(ws_url: str, pcm: np.ndarray, *, chunk_bytes: Optional[int] = None,
                        chunk_pattern: Optional[List[int]] = None, pace: bool = True,
                        name: str = "") -> Dict[str, Any]:
    res: Dict[str, Any] = {"name": name or f"chunking:bytes={chunk_bytes}:pattern={chunk_pattern}:pace={pace}"}
    ws, _ = await open_ws(ws_url)
    try:
        rec = await probe_turn(
            ws, pcm, chunk_bytes=chunk_bytes, chunk_pattern=chunk_pattern, pace=pace,
            trailing_silence_ms=800.0, explicit_eos=True, timeout=45.0,
            expect_turn=True, label=res["name"],
        )
        res["final_received"] = bool(rec.get("final_received"))
        res["error"] = rec.get("error")
        res["asr_text"] = rec.get("asr_text")
        res["llm_text_nonempty"] = bool(rec.get("llm_text"))
        res["client_ttfa_ms"] = rec.get("client_ttfa_ms")
        res["pcm_bytes"] = rec.get("pcm_bytes")
        res["asr_final_count"] = rec.get("asr_final_count")
        alive = await _alive_ping(ws)
        res["alive_same_conn"] = alive
        res["pass"] = bool(rec.get("final_received") and rec.get("llm_text") and
                           (rec.get("pcm_bytes") or 0) > 0 and not rec.get("error"))
        if not alive:
            res["recovery"] = await _recovery_turn(None, ws_url, pcm)
    except Exception as exc:
        res["exception"] = repr(exc)
        res["pass"] = False
        res["recovery"] = await _recovery_turn(None, ws_url, pcm)
    finally:
        try:
            await ws.close()
        except Exception:
            pass
    return res


async def test_odd_then_reset(ws_url: str, pcm: np.ndarray) -> Dict[str, Any]:
    res: Dict[str, Any] = {"name": "odd_prefix_101B_then_reset_then_normal"}
    ws, _ = await open_ws(ws_url)
    try:
        raw = pcm.tobytes()
        # 101-byte truncated frame (odd), then reset control, then full turn
        await ws.send(raw[:101])
        await ws.send(json.dumps({"type": "reset"}))
        await asyncio.sleep(0.1)
        rec = await probe_turn(ws, pcm, trailing_silence_ms=700.0, explicit_eos=True,
                               timeout=45.0, expect_turn=True, label="after_odd_reset")
        res["final_received"] = bool(rec.get("final_received"))
        res["error"] = rec.get("error")
        res["asr_text"] = rec.get("asr_text")
        res["pass"] = bool(rec.get("final_received") and rec.get("llm_text") and not rec.get("error"))
    except Exception as exc:
        res["exception"] = repr(exc)
        res["pass"] = False
        res["recovery"] = await _recovery_turn(None, ws_url, pcm)
    finally:
        try:
            await ws.close()
        except Exception:
            pass
    return res


async def test_large_frame(ws_url: str, pcm: np.ndarray, size_bytes: int = 256 * 1024) -> Dict[str, Any]:
    res: Dict[str, Any] = {"name": f"large_silence_frame_{size_bytes}B"}
    ws, _ = await open_ws(ws_url)
    try:
        t0 = time.perf_counter()
        await ws.send(b"\x00" * size_bytes)
        send_ms = (time.perf_counter() - t0) * 1000.0
        await asyncio.sleep(0.5)
        res["send_ms"] = round(send_ms, 1)
        alive = await _alive_ping(ws)
        res["alive_same_conn"] = alive
        r = await _recovery_turn(ws if alive else None, ws_url, pcm)
        res["recovery"] = r
        res["pass"] = bool(alive and r.get("ok"))
    except Exception as exc:
        res["exception"] = repr(exc)
        res["alive_same_conn"] = False
        res["recovery"] = await _recovery_turn(None, ws_url, pcm)
    finally:
        try:
            await ws.close()
        except Exception:
            pass
    return res


async def test_oversized_frame(ws_url: str, pcm: np.ndarray, size_bytes: int = 17 * 1024 * 1024) -> Dict[str, Any]:
    res: Dict[str, Any] = {"name": f"oversized_silence_frame_{size_bytes}B", "expected_close": 1009}
    ws, _ = await open_ws(ws_url)
    closed_code = None
    try:
        payload = b"\x00" * size_bytes
        try:
            await asyncio.wait_for(ws.send(payload), timeout=20.0)
        except Exception as exc:
            res["send_exc"] = repr(exc)
        # wait for server close or check ping
        await asyncio.sleep(0.8)
        try:
            await asyncio.wait_for(ws.recv(), timeout=2.0)
        except ConnectionClosed as exc:
            closed_code = getattr(exc, "code", None)
            res["close_exc"] = repr(exc)
        except Exception as exc:
            res["recv_exc"] = repr(exc)
        res["closed_code"] = closed_code
        res["alive_same_conn"] = await _alive_ping(ws) if closed_code is None else False
    except Exception as exc:
        res["exception"] = repr(exc)
    finally:
        try:
            await ws.close()
        except Exception:
            pass
    r = await _recovery_turn(None, ws_url, pcm)
    res["recovery"] = r
    res["server_recovered"] = bool(r.get("ok"))
    res["pass"] = bool(r.get("ok") and (closed_code in (1009, None)))
    return res


async def test_disconnect_mid_turn(ws_url: str, ws_url_abort: str, pcm: np.ndarray, phase: str) -> Dict[str, Any]:
    res: Dict[str, Any] = {"name": f"disconnect_{phase}"}
    ws, _ = await open_ws(ws_url)
    try:
        if phase == "mid_pcm":
            raw = pcm.tobytes()
            half = len(raw) // 2
            for i in range(0, half, 1024):
                await ws.send(raw[i : i + 1024])
                await asyncio.sleep(1024 / 2 / 16000.0)
            try:
                ws.transport.abort()
            except Exception:
                await ws.close()
        elif phase == "after_eos_thinking":
            await ws.send(pcm.tobytes())
            await ws.send(json.dumps({"type": "end_of_speech"}))
            await asyncio.sleep(0.12)
            try:
                ws.transport.abort()
            except Exception:
                await ws.close()
        elif phase == "after_first_pcm_speaking":
            # pump PCM + trailing silence + eos concurrently while waiting for first PCM
            async def send_turn():
                step = 512
                for i in range(0, len(pcm), step):
                    await ws.send(pcm[i : i + step].tobytes())
                    await asyncio.sleep(step / 16000.0)
                await ws.send(b"\x00" * 1024)
                await ws.send(json.dumps({"type": "end_of_speech"}))
            sender = asyncio.create_task(send_turn())
            first_pcm = False
            deadline = time.time() + 25.0
            while time.time() < deadline:
                try:
                    msg = await asyncio.wait_for(ws.recv(), timeout=2.0)
                except asyncio.TimeoutError:
                    continue
                except Exception:
                    break
                if isinstance(msg, bytes) and len(msg) >= 8:
                    first_pcm = True
                    break
            res["got_first_pcm_before_disconnect"] = first_pcm
            sender.cancel()
            try:
                await sender
            except BaseException:
                pass
            try:
                ws.transport.abort()
            except Exception:
                await ws.close()
        res["aborted"] = True
    except Exception as exc:
        res["exception"] = repr(exc)
    finally:
        try:
            await ws.close()
        except Exception:
            pass
    await asyncio.sleep(1.2)
    r = await _recovery_turn(None, ws_url, pcm)
    res["recovery"] = r
    res["pass"] = bool(r.get("ok"))
    return res


async def test_concurrent(ws_url: str, pcms: List[np.ndarray]) -> Dict[str, Any]:
    res: Dict[str, Any] = {"name": f"concurrent_clients_{len(pcms)}"}
    conns = []
    try:
        for _ in pcms:
            ws, _ = await open_ws(ws_url)
            conns.append(ws)
        t0 = time.perf_counter()
        async def one(i: int):
            return await probe_turn(
                conns[i], pcms[i], trailing_silence_ms=500.0, explicit_eos=True,
                timeout=120.0, expect_turn=True, label=f"conc{i}",
            )
        recs = await asyncio.gather(*[one(i) for i in range(len(pcms))], return_exceptions=True)
        elapsed = round((time.perf_counter() - t0), 2)
        rows = []
        all_ok = True
        for i, rec in enumerate(recs):
            if isinstance(rec, Exception):
                rows.append({"i": i, "ok": False, "exc": repr(rec)})
                all_ok = False
                continue
            ok = bool(rec.get("final_received") and rec.get("llm_text") and (rec.get("pcm_bytes") or 0) > 0 and not rec.get("error"))
            all_ok = all_ok and ok
            rows.append({
                "i": i,
                "ok": ok,
                "error": rec.get("error"),
                "asr_text": rec.get("asr_text"),
                "client_ttfa_ms": rec.get("client_ttfa_ms"),
                "max_gap_ms": rec.get("max_gap_ms"),
                "clause_audio_mismatch_ms": rec.get("clause_audio_mismatch_ms"),
                "barge_in_count": rec.get("barge_in_count"),
                "pcm_bytes": rec.get("pcm_bytes"),
            })
        res["elapsed_s"] = elapsed
        res["rows"] = rows
        res["pass"] = bool(all_ok)
    except Exception as exc:
        res["exception"] = repr(exc)
        res["pass"] = False
    finally:
        for ws in conns:
            try:
                await ws.close()
            except Exception:
                pass
    return res


async def test_repeated_disconnects(ws_url: str, ws_url_abort: str, pcm: np.ndarray,
                                    run_dir: str, n: int = 12) -> Dict[str, Any]:
    res: Dict[str, Any] = {"name": f"repeated_disconnects_{n}", "n": n}
    res["stats_before"] = stack_stats(run_dir)
    raw = pcm.tobytes()
    fails = 0
    for i in range(n):
        try:
            ws, _ = await open_ws(ws_url)
            # send ~0.25 s of speech then abort without EOS
            part = raw[: min(len(raw), int(0.25 * 16000 * 2))]
            for j in range(0, len(part), 1024):
                await ws.send(part[j : j + 1024])
            try:
                ws.transport.abort()
            except Exception:
                await ws.close()
        except Exception:
            fails += 1
        await asyncio.sleep(0.05)
    await asyncio.sleep(1.5)
    res["stats_after_disconnect_cycles"] = stack_stats(run_dir)
    r = await _recovery_turn(None, ws_url, pcm)
    res["recovery"] = r
    res["open_fail_count"] = fails
    res["pass"] = bool(r.get("ok"))
    return res


async def run_protocol_suite(ws_url: str, run_dir: str, wav_paths: Dict[str, str],
                             out_path: str) -> Dict[str, Any]:
    ws_url_abort = ws_url.replace("ws://", "ws://").replace("127.0.0.1", "127.0.0.1")
    pcm_short, _ = load_pcm(wav_paths["short"])
    pcm_short2, _ = load_pcm(wav_paths["short2"])
    pcm_short3, _ = load_pcm(wav_paths["short3"])
    pcm_short4, _ = load_pcm(wav_paths["short4"])
    results: List[Dict[str, Any]] = []
    res: Dict[str, Any] = {"ws_url": ws_url, "run_dir": run_dir, "tests": results}
    res["stats_before"] = stack_stats(run_dir)

    # idle connection opened early, used at end after >75s idle
    idle_ws, _ = await open_ws(ws_url)
    t_idle0 = time.time()

    results.append(await test_malformed_and_controls(ws_url, pcm_short))
    for raw in ["[]", '"str"', "null", "42", "true"]:
        results.append(await test_non_dict_json(ws_url, pcm_short, raw))
    results.append(await test_wrong_type_text_turn(ws_url, pcm_short, 123))
    results.append(await test_wrong_type_text_turn(ws_url, pcm_short, ["x"]))
    results.append(await test_chunking(ws_url, pcm_short, chunk_bytes=3, pace=False,
                                       name="odd_chunks_3B_unpaced"))
    results.append(await test_chunking(ws_url, pcm_short2, chunk_pattern=[1, 2, 3, 5, 7, 257],
                                       pace=True, name="chunk_pattern_1_2_3_5_7_257_paced"))
    results.append(await test_chunking(ws_url, pcm_short3, chunk_bytes=257, pace=False,
                                       name="odd_chunks_257B_unpaced"))
    results.append(await test_odd_then_reset(ws_url, pcm_short2))
    results.append(await test_large_frame(ws_url, pcm_short, 256 * 1024))
    results.append(await test_oversized_frame(ws_url, pcm_short, 17 * 1024 * 1024))
    results.append(await test_disconnect_mid_turn(ws_url, ws_url_abort, pcm_short, "mid_pcm"))
    results.append(await test_disconnect_mid_turn(ws_url, ws_url_abort, pcm_short, "after_eos_thinking"))
    results.append(await test_disconnect_mid_turn(ws_url, ws_url_abort, pcm_short2, "after_first_pcm_speaking"))
    results.append(await test_concurrent(ws_url, [pcm_short, pcm_short2]))
    results.append(await test_concurrent(ws_url, [pcm_short, pcm_short2, pcm_short3, pcm_short4]))
    results.append(await test_repeated_disconnects(ws_url, ws_url_abort, pcm_short, run_dir, 12))
    results.append(await test_chunking(ws_url, pcm_short2, chunk_bytes=512, pace=False,
                                       name="burst_unpaced_512s_pcm_then_eos"))

    # idle-then-turn
    idle_elapsed = time.time() - t_idle0
    if idle_elapsed < 75.0:
        await asyncio.sleep(75.0 - idle_elapsed)
    idle_elapsed = time.time() - t_idle0
    idle_res: Dict[str, Any] = {"name": "idle_then_turn", "idle_s": round(idle_elapsed, 1)}
    try:
        alive = await _alive_ping(idle_ws)
        idle_res["alive_before_turn"] = alive
        if alive:
            rec = await probe_turn(idle_ws, pcm_short, trailing_silence_ms=500.0,
                                   explicit_eos=True, timeout=45.0, expect_turn=True,
                                   label="idle_after")
            idle_res["final_received"] = bool(rec.get("final_received"))
            idle_res["error"] = rec.get("error")
            idle_res["asr_text"] = rec.get("asr_text")
            idle_res["client_ttfa_ms"] = rec.get("client_ttfa_ms")
            idle_res["pass"] = bool(rec.get("final_received") and rec.get("llm_text") and not rec.get("error"))
        else:
            idle_res["pass"] = False
    except Exception as exc:
        idle_res["exception"] = repr(exc)
        idle_res["pass"] = False
    finally:
        try:
            await idle_ws.close()
        except Exception:
            pass
    results.append(idle_res)

    res["stats_after"] = stack_stats(run_dir)
    res["health_after"] = await health_ok()
    # summary counters
    res["n_tests"] = len(results)
    res["n_pass"] = sum(1 for r in results if r.get("pass"))
    res["n_pass_with_guard"] = sum(1 for r in results if (r.get("pass") or r.get("pass_with_guard")))
    res["n_alive_same_conn"] = sum(1 for r in results if r.get("alive_same_conn"))
    res["n_exceptions"] = sum(1 for r in results if r.get("exception"))
    res["log_push"] = os.environ.get("EDGE_WS_GUARD", "0")
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=2)
    return res


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--ws", default="ws://127.0.0.1:18400/ws/voice")
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--wav-dir", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    wp = {
        "short": os.path.join(a.wav_dir, "e07_rapid_1_open_light.wav"),
        "short2": os.path.join(a.wav_dir, "e07_rapid_2_time_q.wav"),
        "short3": os.path.join(a.wav_dir, "e07_rapid_3_play_music.wav"),
        "short4": os.path.join(a.wav_dir, "e07_rapid_4_math_q.wav"),
    }
    r = asyncio.run(run_protocol_suite(a.ws, a.run_dir, wp, a.out))
    print(json.dumps({k: v for k, v in r.items() if k not in ("tests", "stats_before", "stats_after")}, ensure_ascii=False))
