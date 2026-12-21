#!/usr/bin/env python3
import json

b = json.load(open("/tmp/asr_gelu_eval/texts_before.json"))
a = json.load(open("/tmp/asr_gelu_eval/texts_after.json"))
print("wav                       same   status  before_ms  after_ms")
ok = True
for x, y in zip(b["items"], a["items"]):
    same = x["text"] == y["text"]
    ok = ok and same and x["status"] == 200 and y["status"] == 200
    print(f"{x['wav']:24s} {str(same):6s} {x['status']}/{y['status']} "
          f"{x['asr_ms']:9.1f} {y['asr_ms']:9.1f}")
print(f"\nALL_IDENTICAL = {ok}  ({len(b['items'])} items)")
for x, y in zip(b["items"], a["items"]):
    if x["text"] != y["text"]:
        print("DIFF", x["wav"])
        print("  before:", x["text"])
        print("  after :", y["text"])
