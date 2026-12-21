"""Run unmodified Interrupt and release regressions on ephemeral copies."""
import asyncio
import json
import os
import sys
from unittest.mock import patch
from port import FLAG, ROOT, staged


def main():
    if not __debug__:
        raise RuntimeError('tests require enabled assertions')
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    from dialogue.interrupt import verify as interrupt
    import check_release
    cfg = json.loads((ROOT/'C11.json').read_text())
    with staged() as app:
        for value in ('0', '1'):
            print('C11', FLAG, value, flush=True)
            arm = app.parent / ('test' + value)
            env = {**cfg, FLAG: value, 'APP_VARIANT': str(app)}
            arm.with_suffix('.json').write_text(json.dumps(env))
            with patch.dict(os.environ, {**interrupt.fixture.ENV, **env, 'LLM_PID_FILE':''}, clear=True):
                asyncio.run(asyncio.wait_for(interrupt.exercise(interrupt.load(app)), timeout=35))
            check_release.suite(str(arm))


if __name__ == '__main__':
    main()
