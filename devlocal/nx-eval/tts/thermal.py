"""Limit independent TTS request duty cycle, outside the measured request.
Uses the same frozen list, packets, retries, timers and client as the unpaced run.
"""
import asyncio, hashlib, json, os, sys, time
from pathlib import Path
import clause_eval, heldout

SENSOR = Path('/sys/class/thermal/thermal_zone8/temp')

class Pacing:
    def __init__(self, out, sensor=SENSOR, clock=time.monotonic, wait=time.sleep):
        self.sensor, self.clock, self.wait = sensor, clock, wait
        self.out, self.count = out, 0

    def before(self):
        start = self.clock()
        initial = int(self.sensor.read_text())
        current = initial
        while current > 75800:
            if current >= 84000 or self.clock()-start >= 90:
                raise RuntimeError(('thermal admission', current))
            self.wait(.5)
            current = int(self.sensor.read_text())
        if current < 10000:
            raise RuntimeError('invalid thermal zone')
        self.count += 1
        print(json.dumps(dict(index=self.count, before_mC=initial, start_mC=current,
            wait_s=round(self.clock()-start,3))), file=self.out, flush=True)


def run(mode, root, pace):
    if mode == 'direct':
        def request(port, text):
            pace.before()
            return heldout.probe.request(port, text)
        return heldout.run(root, 18404, request)
    # The gateway timer starts inside the loop after each item has been retrieved.
    assert mode in ('dev','holdout')
    original = clause_eval.corpus
    class Paced(dict):
        def items(self):
            if getattr(self, '_consumed', False):
                return super().items()
            self._consumed=True
            return self._timed()
        def _timed(self):
            for pair in super().items():
                pace.before()
                yield pair
    def corpus(key):
        texts, refs = original(key)
        return Paced(texts), refs
    clause_eval.corpus = corpus
    try:
        asyncio.run(clause_eval.main(mode))
    finally:
        clause_eval.corpus = original
    return 0

if __name__=='__main__':
    assert __debug__ and len(sys.argv)==2
    root=Path(os.environ['RUN_DIR'])
    assert json.loads((root/'invocation.json').read_text())['parts']=='tts'
    hashes=json.loads((root/'sha.json').read_text())
    for mod in (Path(__file__),Path(clause_eval.__file__),Path(heldout.__file__),Path(heldout.probe.__file__)):
        assert hashes[str(mod.resolve())]==hashlib.sha256(mod.read_bytes()).hexdigest()
    with (root/'thermal.jsonl').open('x') as fp:
        pace=Pacing(fp)
        rc=run(sys.argv[1],root,pace)
        assert pace.count==(24 if sys.argv[1]=='dev' else 48),pace.count
        raise SystemExit(rc)
