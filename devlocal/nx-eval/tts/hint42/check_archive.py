"""Check candidate identity and punctuation eligibility only. No model or transport."""
import hashlib
import json
import os
from pathlib import Path
import sys
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT/'apps/Hint42'
RUN = ROOT/'runs/clause33F32'
sys.path.insert(0, str(APP/'gateway'))
with patch.dict(sys.modules, {k: Mock() for k in ('turn_detector','fastapi','httpx')}):
    import session_orchestrator as gateway
    import hint42


def main():
    if not __debug__:
        raise ValueError('run with assertions enabled')
    archived = json.loads((RUN/'results.json').read_text())
    hashes = json.loads((RUN/'sha.json').read_text())
    for file in ('gateway/session_orchestrator.py','workers/qwen3_tts_server.py'):
        assert [v for k,v in hashes.items() if k.endswith('Edge28/'+file)] == [hashlib.sha256((ROOT/'apps/Edge28'/file).read_bytes()).hexdigest()]
    env = json.loads((RUN/'env.json').read_text())
    env.update(json.loads((ROOT/'H42.json').read_text()))
    v = gateway.VoiceSession.__new__(gateway.VoiceSession)
    retries = eligible = 0
    with patch.dict(os.environ,env,clear=True):
        hints = hint42.create()
        for r in archived['rows']:
            text = archived['texts'][r['key']]
            candidates = v._tts_robust_candidates(text)
            meta = r['gateway']
            assert candidates == meta['candidates']
            assert meta['tts_text'] == candidates[meta['attempts']-1]
            if meta['attempts'] > 1:
                retries += 1
                trial = hints.begin(text,candidates,('offline',0,24000),{})
                eligible += int(bool(trial) and meta['attempts'] <= trial.variants
                                and not meta['failed'] and not meta['tail_cut'])
    print(json.dumps(dict(candidate_lists_matched=len(archived['rows']), retries=retries,
                          matching_terminal_punctuation_retries=eligible), sort_keys=True))


if __name__ == '__main__':
    main()
