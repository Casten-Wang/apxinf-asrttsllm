"""Repeat the unchanged long_kv prompt order with admission before each request."""
import json, os, runpy, sys, hashlib, time
from pathlib import Path
import common
root=Path(os.environ['RUN_DIR'])
assert __debug__ and json.loads((root/'invocation.json').read_text())['parts']=='llm'
script=Path(__file__).with_name('long_kv.py')
hashes=json.loads((root/'sha.json').read_text())
for mod in (Path(__file__),script,Path(common.__file__)):
    assert hashes[str(mod.resolve())]==hashlib.sha256(mod.read_bytes()).hexdigest()
sensor=Path('/sys/class/thermal/thermal_zone8/temp')
original=common.chat
with (root/'thermal.jsonl').open('x',buffering=1) as out:
    def paced(*args,**kwargs):
        start=time.monotonic();initial=current=int(sensor.read_text())
        while 77000<current<84000 and time.monotonic()-start<90:
            time.sleep(.5);current=int(sensor.read_text())
        if not 10000<=current<=77000:raise RuntimeError(('admission',current))
        print(json.dumps(dict(before_mC=initial,start_mC=current,wait_s=time.monotonic()-start)),file=out)
        return original(*args,**kwargs)
    common.chat=paced
    runpy.run_path(str(script),run_name='__main__')
