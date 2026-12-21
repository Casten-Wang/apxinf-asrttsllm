import base64, io, json, os, socket, struct, sys, time, wave, urllib.request

PORT = int(sys.argv[1]); OUT = sys.argv[2]; TAG = sys.argv[3]
os.makedirs(OUT, exist_ok=True)

DECL = ["今天北京的最高气温是十八度。",
        "这趟列车预计在下午三点二十分到达。",
        "会议已经改到周五上午十点举行。",
        "附近有一家二十四小时营业的便利店。",
        "明天的航班因为天气原因取消了。"]
IMP = ["请把会议纪要发给全体成员。",
       "打开客厅的灯。",
       "把音量调到百分之三十。",
       "提醒我半小时后吃药。",
       "帮我预订一张去上海的火车票。"]

def speak(text):
    conn = socket.create_connection(("127.0.0.1", PORT), timeout=120)
    conn.settimeout(120)
    conn.sendall((json.dumps({"text": text}) + "\n").encode())
    buf = b""; pcm = bytearray(); chunks = 0; first = None
    t0 = time.perf_counter()
    while True:
        while len(buf) < 4:
            p = conn.recv(65536)
            if not p: break
            buf += p
        if len(buf) < 4: break
        (ln,) = struct.unpack("<I", buf[:4]); buf = buf[4:]
        if ln == 0: break
        need = ln; body = buf[:need]; buf = buf[need:]
        while len(body) < need:
            p = conn.recv(65536)
            if not p: break
            body += p
        if first is None: first = (time.perf_counter() - t0) * 1e3
        chunks += 1; pcm += body
    conn.close()
    return bytes(pcm), first, time.perf_counter() - t0, chunks

def asr(pcm):
    body = json.dumps({"pcm_s16le_b64": base64.b64encode(pcm).decode(), "sample_rate": 24000}).encode()
    req = urllib.request.Request("http://127.0.0.1:8101/transcribe", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode())

PUNCT = set("，。、？！：；（）,.?!:;() \t\r\n")
def norm(s):
    return "".join(c for c in s if c not in PUNCT)

def cer(ref, hyp):
    r, h = norm(ref), norm(hyp)
    if not r: return 0.0
    prev = list(range(len(h) + 1))
    for i, rc in enumerate(r, 1):
        cur = [i] + [0] * len(h)
        for j, hc in enumerate(h, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (rc != hc))
        prev = cur
    return prev[-1] / len(r)

rows = []
items = [("DECL", t) for t in DECL] + [("IMP", t) for t in IMP]
print("idx\ttype\tchars\tchunks\taudio_s\tfirst_ms\tsynth_s\tCER\tASR_text")
for i, (kind, text) in enumerate(items, 1):
    pcm, first, wall, chunks = speak(text)
    wav = os.path.join(OUT, "%s_%02d.wav" % (TAG, i))
    with wave.open(wav, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
        w.writeframes(pcm)
    audio_s = len(pcm) / 48000.0
    try:
        res = asr(pcm); hyp = res.get("text", ""); asr_ms = res.get("asr_ms")
    except Exception as e:
        hyp = "ASR_FAIL:%r" % (e,); asr_ms = None
    e = cer(text, hyp)
    rows.append(dict(idx=i, kind=kind, text=text, chars=len(text), chunks=chunks,
                     audio_s=round(audio_s, 2), first_ms=round(first or 0, 1),
                     synth_s=round(wall, 2), hyp=hyp, cer=round(e, 4), asr_ms=asr_ms))
    print("%d\t%s\t%d\t%d\t%.2f\t%.1f\t%.2f\t%.3f\t%s" % (i, kind, len(text), chunks, audio_s, first or 0, wall, e, hyp))
    sys.stdout.flush()
json.dump(rows, open(os.path.join(OUT, TAG + "_rows.json"), "w"), ensure_ascii=False, indent=1)
print("saved", os.path.join(OUT, TAG + "_rows.json"))
