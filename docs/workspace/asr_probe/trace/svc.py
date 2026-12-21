import json
import urllib.request
import numpy as np

x = (0.02 * np.sin(2 * np.pi * 440 * np.arange(16000) / 16000)).astype("<f4")
body = json.dumps({"audio": x.tolist(), "sample_rate": 16000,
                   "language": "Chinese", "max_new_tokens": 16}).encode()
req = urllib.request.Request("http://127.0.0.1:8101/transcribe", data=body,
                             headers={"Content-Type": "application/json"})
try:
    with urllib.request.urlopen(req, timeout=180) as r:
        print("HTTP", r.status)
        print(r.read().decode()[:400])
except Exception as e:
    print("ERR", type(e).__name__, e)
