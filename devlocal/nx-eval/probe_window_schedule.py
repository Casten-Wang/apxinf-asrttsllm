import os, sys, json, time, socket, struct, subprocess, hashlib, argparse
import numpy as np

PY = "/home/wwxq/Projects/users/wangchaofan/apxinf-voice/.venv/bin/python"
ROOT = "/home/wwxq/apxopt/results/nx_eval_953de4"


def rx(c, n):
    b = bytearray()
    while len(b) < n:
        p = c.recv(n - len(b))
        if not p:
            raise EOFError
        b += p
    return bytes(b)


def analyze(pcm, chunk_walls):
    x = np.frombuffer(pcm, "<i2").astype(np.float32) / 32768.0
    win = 120
    w = x[: len(x) // win * win].reshape(-1, win)
    rms = np.sqrt(np.mean(w * w, axis=1))
    act = rms > 0.010

    def lead(a):
        idx = np.flatnonzero(a)
        return int(idx[0] * 5) if len(idx) else None

    def conf4(a):
        for j in range(len(a)):
            if a[max(0, j - 9): j + 1].sum() >= 4:
                return j
        return None

    c4j = conf4(act)
    def wall_of_ms(ms):
        for wt, endms in chunk_walls:
            if endms >= ms - 0.01:
                return wt
        return None

    wall_c4 = wall_of_ms((c4j + 1) * 5) if c4j is not None else None
    runs = []
    k = 0
    while k < len(act):
        if not act[k]:
            m = k
            while m < len(act) and not act[m]:
                m += 1
            if (m - k) * 5 >= 100:
                runs.append((k * 5, (m - k) * 5))
            k = m
        else:
            k += 1

    # Simulate the J74 confirm-onset cluster scan (4-of-10, preroll 30ms)
    # before the optional min-burst extension.
    floor0 = None
    end_windows = None
    if c4j is not None:
        n = c4j + 1
        horizon = 10
        cluster = n - 1
        sil_run = 0
        j = n - 2
        low = max(0, n - horizon)
        while j >= low:
            if act[j]:
                cluster = j
                sil_run = 0
            else:
                sil_run += 1
                if sil_run >= 4:
                    break
            j -= 1
        steps = 0
        k = cluster - 1
        fl = cluster
        while k >= 0 and steps < 6 and not act[k]:
            fl = k
            k -= 1
            steps += 1
        floor0 = fl * 5
        # The packet that carries confirmation ends at wall_c4; all PCM up to
        # its end is buffered when the gateway flushes the first packet.
        for i, (wt, endms) in enumerate(chunk_walls):
            if wt == wall_c4:
                end_windows = endms // 5
                break

    sims = {}
    if c4j is not None and end_windows:
        lead_ms = lead(act)
        for burst in (0, 60, 80, 100, 120, 150, 185):
            n = end_windows
            fl = floor0 // 5
            while fl > 0 and burst > 0 and (n - fl) < int(round(burst / 5)) and not act[fl - 1]:
                fl -= 1
            first_packet_ms = (n - fl) * 5
            onset_wall = (wall_c4 + max(0, (lead_ms or 0) - fl * 5)) if wall_c4 is not None else None
            sims[str(burst)] = dict(floor_ms=fl * 5, first_packet_ms=first_packet_ms,
                                    onset_from_tts=round(onset_wall, 1) if onset_wall is not None else None)
    return dict(audio_ms=round(len(pcm) / 48.0, 1), lead10=lead(act),
                conf_4of10=(c4j + 1) * 5 if c4j is not None else None,
                wall_c4=wall_c4, floor_ms=floor0, runs_ge100=runs, sims=sims)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--texts-file", default=os.path.join(ROOT, "probe_window_texts.json"))
    ap.add_argument("--outdir", default=os.environ.get("RUN_DIR", os.path.join(ROOT, "probe_out")))
    args = ap.parse_args()
    texts = json.load(open(args.texts_file, encoding="utf-8"))
    outdir = args.outdir
    os.makedirs(outdir, exist_ok=True)
    worker = os.environ.get("TTS_WORKER", os.path.join(ROOT, "apps/Joint74/workers/qwen3_tts_server.py"))
    lib = os.environ.get("TTS_LIB_DIR", "/home/wwxq/apxopt/libs/tts_sample")
    port = int(os.environ.get("TTS_PROBE_PORT", "18417"))
    pass_keys = [
        "APXINF_QWEN3TTS_MAX_WINDOW", "APXINF_QWEN3TTS_STREAM_FRAMES",
        "APXINF_QWEN3TTS_WINDOW_SCHEDULE", "APXINF_QWEN3TTS_FIXED_WINDOW",
        "APXINF_QWEN3TTS_CODEC_OVERLAP", "APXINF_QWEN3TTS_CODEC_OVERLAP_HORIZON",
        "APXINF_QWEN3TTS_CODEC_BUCKETS", "APXINF_QWEN3TTS_CODEC_SHARED_BUCKET",
    ]
    env = {**os.environ,
        "QWEN3_TTS_LIB_DIR": lib,
        "APXINF_TTS_MODEL_DIR": "/home/wwxq/models/Qwen3-TTS-12Hz-1.7B-int8",
        "APXINF_QWEN3TTS_VOICEPACK": "/home/wwxq/.nx16g/vp_17",
        "QWEN3_TTS_HOST": "127.0.0.1", "QWEN3_TTS_PORT": str(port),
        "TTS_COMPLETION_V1": "1", "TTS_STOP_SILENCE": "0",
        "QWEN3_TTS_REUSE_PCM": "1",
        "APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS": "1",
        "APXINF_TTS_PREFILL_GRAPH_BUCKETS": "2",
        "APXINF_QWEN3TTS_CODEC_BUCKETS": "4,16,28",
        "APXINF_QWEN3TTS_CODEC_GRAPHS": "3",
        "APXINF_QWEN3TTS_CODEC_SHARED_BUCKET": "28",
        "APXINF_QWEN3TTS_MAX_WINDOW": "3",
        "APXINF_QWEN3TTS_STREAM_FRAMES": "1",
        "APXINF_QWEN3TTS_TIMING": "1",
        "APXINF_QWEN3TTS_PREFILL_BUCKET": "16",
        "LD_LIBRARY_PATH": "/usr/local/cuda/targets/aarch64-linux/lib:" + os.environ.get("LD_LIBRARY_PATH", ""),
    }
    # Preserve explicit operator overrides from the arm config.
    for key in pass_keys:
        if key in os.environ and os.environ[key] != "":
            env[key] = os.environ[key]
        elif key in env and key in ("APXINF_QWEN3TTS_WINDOW_SCHEDULE",):
            env[key] = os.environ[key]
    # Write exact env used (no secrets) for evidence.
    keep = {k: v for k, v in env.items() if k.startswith(("APXINF_", "QWEN3_", "TTS_", "EDGE_"))}
    json.dump(keep, open(os.path.join(outdir, "worker_env.json"), "w"), indent=2, sort_keys=True)
    lp = os.path.join(outdir, "probe.log")
    with open(lp, "w") as log:
        p = subprocess.Popen([PY, worker], stdout=log, stderr=subprocess.STDOUT, env=env, cwd=outdir)
    summary = []
    try:
        for _ in range(600):
            if "listening on" in open(lp).read():
                break
            if p.poll() is not None:
                raise RuntimeError("worker exited early")
            time.sleep(.2)
        else:
            raise TimeoutError("worker did not listen")
        for i, t in enumerate(texts):
            with socket.create_connection(("127.0.0.1", port), timeout=180) as c:
                c.settimeout(180)
                t0 = time.monotonic()
                c.sendall((json.dumps({"text": t, "completion_v1": True},
                                      ensure_ascii=False) + "\n").encode())
                frames = []
                chunk_walls = []
                cum = 0
                while True:
                    n, = struct.unpack("<I", rx(c, 4))
                    if n == 0:
                        break
                    data = rx(c, n)
                    frames.append(data)
                    cum += n
                    chunk_walls.append([round((time.monotonic() - t0) * 1000, 1), cum // 48])
                tr = rx(c, 4).decode("ascii", "replace")
            total_wall = round((time.monotonic() - t0) * 1000, 1)
            pcm = b"".join(frames)
            open(os.path.join(outdir, "raw_%02d.pcm" % i), "wb").write(pcm)
            row = dict(i=i, text=t, status=tr, wall_ms=total_wall,
                       nchunks=len(chunk_walls), sha=hashlib.sha256(pcm).hexdigest(),
                       chunks=chunk_walls[:16], **analyze(pcm, chunk_walls))
            summary.append(row)
            print(json.dumps({k: v for k, v in row.items() if k != "chunks"},
                             ensure_ascii=False), flush=True)
        json.dump(summary, open(os.path.join(outdir, "summary.json"), "w"),
                  ensure_ascii=False, indent=1)
    finally:
        p.terminate()
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait(timeout=5)


if __name__ == "__main__":
    main()
