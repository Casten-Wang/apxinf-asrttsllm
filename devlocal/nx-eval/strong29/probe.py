"""Synthesize only the unique clause spans changed by the strong boundary rule."""
import json,sys,os,hashlib
from pathlib import Path as P
base=P(__file__).resolve().parents[1]
sys.path.insert(0,str(base/'tts'))
import thermal

def run():
    out=P(os.environ['RUN_DIR']); meta=json.loads((out/'invocation.json').read_text())
    assert __debug__ and meta['parts']=='tts' and meta['arm']=='C11'
    sha=json.loads((out/'sha.json').read_text())
    plan=P(__file__).with_name('plan.json')
    for f in [P(__file__),P(thermal.__file__),P(thermal.clause_eval.__file__),P(thermal.heldout.probe.__file__)]:
        assert sha[str(f.resolve())]==hashlib.sha256(f.read_bytes()).hexdigest()
    (out/'plan.json').write_bytes(plan.read_bytes())
    texts=json.loads(plan.read_text())['texts']
    assert len(texts)==14 and all(texts.values())
    thermal.clause_eval.corpus=lambda mode:(texts,texts.copy())
    with (out/'thermal.jsonl').open('x') as fp:
        pace=thermal.Pacing(fp);thermal.run('dev',out,pace);assert pace.count==len(texts)
if __name__=='__main__':run()
