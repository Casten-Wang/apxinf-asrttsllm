import base64, json, os, sys, urllib.request, wave
import numpy as np
from scipy.signal import resample_poly

OUT = sys.argv[1]; TAG = sys.argv[2]
rows = json.load(open(os.path.join(OUT, TAG + "_rows.json")))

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

def transcribe(pcm16, sr=16000):
    body = json.dumps({"pcm_s16le_b64": base64.b64encode(pcm16.tobytes()).decode(),
                       "sample_rate": sr}).encode()
    req = urllib.request.Request("http://127.0.0.1:8101/transcribe", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read().decode())

print("idx\ttype\tchars\taudio_s\tsynth_s\tfirst_ms\tASR_text\tCER")
out = []
enum = 0
for row in rows:
    wav = os.path.join(OUT, "%s_%02d.wav" % (TAG, row["idx"]))
    with wave.open(wav) as w:
        sr = w.getframerate()
        raw = w.readframes(w.getnframes())
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if sr != 16000:
        x = resample_poly(x, 16000, sr)
    pcm16 = np.clip(x * 32767.0, -32768, 32767).astype(np.int16)
    try:
        res = transcribe(pcm16)
        hyp = res.get("text", "")
    except Exception as e:
        hyp = "ASR_FAIL:%r" % (e,)
    e = cer(row["text"], hyp)
    row["hyp"] = hyp
    row["cer"] = round(e, 4)
    out.append(row)
    flag = " <== 嗯。" if norm(hyp) in ("嗯", "嗯。", "嗯嗯") else ""
    if row["kind"] == "IMP" and norm(hyp).startswith("嗯") and len(norm(hyp)) <= 4:
        enum += 1
    print("%d\t%s\t%d\t%.2f\t%.2f\t%.1f\t%s\t%.3f%s" % (
        row["idx"], row["kind"], row["chars"], row["audio_s"], row["synth_s"],
        row["first_ms"], hyp, e, flag))
    sys.stdout.flush()

json.dump(out, open(os.path.join(OUT, TAG + "_cer.json"), "w"), ensure_ascii=False, indent=1)
decl = [r for r in out if r["kind"] == "DECL"]
imp = [r for r in out if r["kind"] == "IMP"]
def m(rs, k): return sum(r[k] for r in rs) / len(rs)
print("\n# %s: DECL meanCER=%.3f  IMP meanCER=%.3f" % (TAG, m(decl, "cer"), m(imp, "cer")))
print("# %s: 嗯-only IMP count = %d / 5" % (TAG, enum))
