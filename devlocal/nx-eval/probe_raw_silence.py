import os, sys, json, time, socket, struct, subprocess, hashlib
import numpy as np

WORKER = "/home/wwxq/apxopt/results/nx_eval_953de4/apps/Joint71/workers/qwen3_tts_server.py"
PY = "/home/wwxq/Projects/users/wangchaofan/apxinf-voice/.venv/bin/python"
LIB = "/home/wwxq/apxopt/libs/tts_sample"
OUTDIR = "/home/wwxq/apxopt/results/nx_eval_953de4/tts_sample_eval/raw_silence"

TEXTS = [
    # J69 clauses
    "杭州有很多好。，。", "玩的地方，比如西湖。", "灵隐寺、雷峰塔等！。",
    "睡个好觉需要。，。", "规律作息、保持心情放松。", "避免睡前过度使用电子设备！。",
    "我是MiniCPM。", "系列模型，由面壁智能（ModelBest）和OpenBMB开源社区开发。",
    "学习英语。", "可以多听、多说。", "多读、多写，保持每天练习的习惯！。",
    "您刚才问。，。", "的是“今天适合去公园散步吗？",
    "推荐《小王子。", "》，这本书能让人平静下来！", "适合睡前阅读！。",
    "周末在家。", "周末在家",
    # J70/J67 variants
    "玩的景点，比如西湖。", "灵隐寺和龙井村。，。",
    "保持规律作息。，。", "减少睡前屏幕时间！。", "营造舒适睡眠环境！", "这些方法有助于改善睡眠质量！",
    "多听多说！", "多读多写，坚持每天练习！", "效果会更好！。",
    "的是“今天适合去公园散步吗？", "”这个问题！",
    "今天天气晴朗。，。", "公园里空气清新！。", "是个很好的散步时机！。",
    "建议带上水壶和防晒用品！", "注意保持水分和防晒哦！。",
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
    "QWEN3_TTS_HOST": "127.0.0.1", "QWEN3_TTS_PORT": "18414",
    "TTS_COMPLETION_V1": "1", "TTS_STOP_SILENCE": "0",
    "QWEN3_TTS_REUSE_PCM": "1",
    "APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS": "1",
    "APXINF_TTS_PREFILL_GRAPH_BUCKETS": "2",
    "APXINF_QWEN3TTS_CODEC_BUCKETS": "4,16,28",
    "APXINF_QWEN3TTS_CODEC_GRAPHS": "3",
    "APXINF_QWEN3TTS_CODEC_SHARED_BUCKET": "28",
    "APXINF_QWEN3TTS_CODEC_OVERLAP": "0",
    "APXINF_QWEN3TTS_MAX_WINDOW": "3",
    "APXINF_QWEN3TTS_STREAM_FRAMES": "2",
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
        with socket.create_connection(("127.0.0.1", 18414), timeout=180) as c:
            c.settimeout(180)
            t0 = time.monotonic()
            c.sendall((json.dumps({"text": t, "completion_v1": True}, ensure_ascii=False) + "\n").encode())
            frames = []
            while True:
                n, = struct.unpack("<I", rx(c, 4))
                if n == 0:
                    break
                frames.append(rx(c, n))
            tr = rx(c, 4).decode("ascii", "replace")
        pcm = b"".join(frames)
        fn = os.path.join(OUTDIR, "raw_%02d.pcm" % i)
        open(fn, "wb").write(pcm)
        x = np.frombuffer(pcm, "<i2").astype(np.float32) / 32768.0
        win = 120
        w = x[: len(x) // win * win].reshape(-1, win)
        rms = np.sqrt(np.mean(w * w, axis=1))
        act = rms > 0.010
        act3 = rms > 0.003
        def lead(a):
            idx = np.flatnonzero(a)
            return int(idx[0] * 5) if len(idx) else None
        def conf(a):
            for j in range(len(a)):
                seg = a[: j + 1][-20:]
                if seg[-10:].sum() >= 4 or (a[j] and seg.sum() >= 2):
                    return (j + 1) * 5
            return None
        # contiguous silence runs > 180 ms (5ms windows)
        runs = []
        k = 0
        while k < len(act):
            if not act[k]:
                m = k
                while m < len(act) and not act[m]:
                    m += 1
                if (m - k) * 5 >= 180:
                    runs.append((k * 5, (m - k) * 5))
                k = m
            else:
                k += 1
        row = dict(i=i, text=t, status=tr, audio_ms=round(len(pcm) / 48.0, 1),
                   lead10=lead(act), conf10=conf(act), lead3=lead(act3), conf3=conf(act3),
                   runs_ge180=runs, sil_total_ms=int((~act).sum() * 5),
                   wall_ms=round((time.monotonic() - t0) * 1000, 1),
                   sha=hashlib.sha256(pcm).hexdigest()[:12])
        summary.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    open(os.path.join(OUTDIR, "summary.json"), "w").write(json.dumps(summary, ensure_ascii=False, indent=1))
finally:
    p.terminate()
    p.wait(timeout=10)
    log.close()
