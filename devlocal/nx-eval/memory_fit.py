"""Check isolated ASR memory and original outputs before allowing a new stack smoke."""
import json,sys
from pathlib import Path
from resources import summarize

def isolate(arm,label):
    root=Path('runs')/label
    inv=json.loads((root/'invocation.json').read_text());m=summarize(root)
    assert (inv['arm'],inv['parts'])==(arm,'asr') and m['exit_ok'] and not m['safety_stop']
    src=json.loads(Path('runs/asrA/asr.json').read_text()); dst=json.loads((root/'asr.json').read_text())
    assert dst['complete'] and src['manifest_sha256']==dst['manifest_sha256'] and len(dst['items'])>=56
    base={r['id']:r for r in src['items']};rows=dst['items'];assert len({r['id'] for r in rows})==len(rows)
    for r in rows:
        ref=base[r['id']];assert ref['ok'] and r['ok'] and ref['sha256']==r['sha256'] and ref['ref']==r['ref']
    changed=[r['id'] for r in rows if any(r[k]!=base[r['id']][k] for k in ('text','stopped_reason','valid_tokens'))]
    delta=sum(r['edits']-base[r['id']]['edits'] for r in rows)
    used=m['before_MiB']-m['min_available_MiB']; print(label,'paired',len(rows),'changed',len(changed),'edit delta',delta,'drop MiB',round(used,2),flush=True)
    assert used<3000 and m['extra_swap_MiB']<32 and m['peak_C']<84,'review isolated memory before stack'
    assert abs(delta)<=3 and len(changed)<=.05*len(rows),'review changed ASR'
if __name__=='__main__':isolate(*sys.argv[1:])
