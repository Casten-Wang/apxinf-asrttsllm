import os, sys, json, time, socket, struct, subprocess, hashlib
import numpy as np

WORKER = "/home/wwxq/apxopt/results/nx_eval_953de4/apps/Joint72/workers/qwen3_tts_server.py"
PY = "/home/wwxq/Projects/users/wangchaofan/apxinf-voice/.venv/bin/python"
LIB = "/home/wwxq/apxopt/libs/tts_sample"
OUTDIR = "/home/wwxq/apxopt/results/nx_eval_953de4/tts_sample_eval/raw_silence4"
PORT = 18417

TEXTS = [
    # q00
    "公园里空气清新，", "公园里空气清新。", "公园里空气清新。，。",
    "是个很好的散步时机。，。", "是个很好的散步时机！。",
    # q03
    "玩的景点，比如西湖。", "灵隐寺和龙井村。", "灵隐寺和龙井村！",
    # q04
    "保持规律作息。",
    # q07
    "最好，因为它清凉解暑！", "最好，因为它清凉解暑。",
    "最好，因为它清凉解暑", "最好，因为它清凉解暑。，。",
    "还能补充水分！。", "还能补充水分！", "还能补充水分。",
    # q08
    "多读多写，坚持每天练习！",
    # q09
    "周末在家",
    "可以看书、看电影。", "可以看书、看电影", "可以看书、看电影！",
    "做家务或者学习新技能！", "做家务或者学习新技能。", "做家务或者学习新技能",
    "保持生活充实！。", "保持生活充实！", "保持生活充实。",
    # baselines / known
    "今天天气晴朗。，。", "今天天气晴朗。",
    "一加一等于二。，。", "一加一等于二。",
    "杭州有很多好。", "杭州有很多好。，。",
    "为什么小鸟飞", "为什么小鸟飞。",
    "我是MiniCPM。",
    "夏天吃西瓜。",
    "多听多说！",
    "效果会更好！。",
    "不客气！", "再见！。",
    "您刚才问。，。", "您刚才问。",
    "建议带上水壶和防晒用品！",
    "注意保持水分和防晒哦！。",
    "这些方法有助于改善睡眠质量！",
    "营造舒适睡眠环境！",
    "减少睡前屏幕时间。",
    "这是数学的基本规则。",
    "这本书能让人平静下来。，。",
]

def rx(c, n):
    b = bytearray()
    while len(b) < n:
        p = c.recv(n - len(b))
        if not p:
            raise EOFError
        b += p
    return bytes(b)

os.makedirs(OUTDIR, exist_ok=True)
env = {**os.environ,
    "QWEN3_TTS_LIB_DIR": LIB,
    "APXINF_TTS_MODEL_DIR": "/home/wwxq/models/Qwen3-TTS-12Hz-1.7B-int8",
    "APXINF_QWEN3TTS_VOICEPACK": "/home/wwxq/.nx16g/vp_17",
    "QWEN3_TTS_HOST": "127.0.0.1", "QWEN3_TTS_PORT": str(PORT),
    "TTS_COMPLETION_V1": "1", "TTS_STOP_SILENCE": "0",
    "QWEN3_TTS_REUSE_PCM": "1",
    "APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS": "1",
    "APXINF_TTS_PREFILL_GRAPH_BUCKETS": "2",
    "APXINF_QWEN3TTS_CODEC_BUCKETS": "4,16,28",
    "APXINF_QWEN3TTS_CODEC_GRAPHS": "3",
    "APXINF_QWEN3TTS_CODEC_SHARED_BUCKET": "28",
    "APXINF_QWEN3TTS_CODEC_OVERLAP": "0",
    "APXINF_QWEN3TTS_MAX_WINDOW": "3",
    "APXINF_QWEN3TTS_STREAM_FRAMES": "1",
    "APXINF_QWEN3TTS_TIMING": "1",
    "APXINF_QWEN3TTS_PREFILL_BUCKET": "16",
    "LD_LIBRARY_PATH": "/usr/local/cuda/targets/aarch64-linux/lib:" + os.environ.get("LD_LIBRARY_PATH", ""),
}
lp = os.path.join(OUTDIR, "probe.log")
log = open(lp, "w")
p = subprocess.Popen([PY, WORKER], stdout=log, stderr=subprocess.STDOUT, env=env, cwd=OUTDIR)
summary = []
try:
    for _ in range(300):
        if "listening on" in open(lp).read():
            break
        time.sleep(.2)
    for i, t in enumerate(TEXTS):
        with socket.create_connection(("127.0.0.1", PORT), timeout=180) as c:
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
        open(os.path.join(OUTDIR, "raw_%02d.pcm" % i), "wb").write(pcm)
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
        def conf_fast(a):
            for j in range(len(a)):
                seg = a[max(0, j - 19): j + 1]
                if seg[-10:].sum() >= 4 or (a[j] and seg.sum() >= 2):
                    return j
            return None
        c4j = conf4(act)
        cfj = conf_fast(act)
        def wall_of_ms(ms, cw):
            for wt, endms in cw:
                if endms >= ms - 0.01:
                    return wt
            return None
        wall_c4 = wall_of_ms((c4j + 1) * 5, chunk_walls) if c4j is not None else None
        wall_cf = wall_of_ms((cfj + 1) * 5, chunk_walls) if cfj is not None else None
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
        # Simulate J73 confirm-onset cluster scan (4-of-10, preroll 30ms).
        floor_ms = None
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
            floor_ms = fl * 5
        wall_floor = wall_of_ms(floor_ms, chunk_walls) if floor_ms is not None else None
        row = dict(i=i, text=t, status=tr, audio_ms=round(len(pcm) / 48.0, 1),
                   lead10=lead(act), conf_fast=(cfj + 1) * 5 if cfj is not None else None,
                   conf_4of10=(c4j + 1) * 5 if c4j is not None else None,
                   wall_cf=wall_cf, wall_c4=wall_c4, floor_ms=floor_ms,
                   wall_floor=wall_floor, runs_ge100=runs,
                   wall_ms=total_wall, nchunks=len(chunk_walls),
                   chunks=chunk_walls[:12],
                   sha=hashlib.sha256(pcm).hexdigest()[:12])
        summary.append(row)
        print(json.dumps({k: v for k, v in row.items() if k != "chunks"}, ensure_ascii=False), flush=True)
    open(os.path.join(OUTDIR, "summary.json"), "w").write(json.dumps(summary, ensure_ascii=False, indent=1))
finally:
    p.terminate()
    p.wait(timeout=10)
    log.close()
