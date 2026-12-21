import base64
import json
import urllib.request

import numpy as np

x = (0.02 * np.sin(2 * np.pi * 440 * np.arange(16000) / 16000) * 32767).astype("<i2")
body = json.dumps({"pcm_s16le_b64": base64.b64encode(x.tobytes()).decode(),
                   "sample_rate": 16000}).encode()
req = urllib.request.Request("http://127.0.0.1:8101/transcribe", data=body,
                             headers={"Content-Type": "application/json"})
try:
    with urllib.request.urlopen(req, timeout=300) as r:
        print("HTTP", r.status)
        print(r.read().decode()[:500])
except Exception as e:
    print("ERR", type(e).__name__, e)
    try:
        print(e.read().decode()[:400])
    except Exception:
        pass
