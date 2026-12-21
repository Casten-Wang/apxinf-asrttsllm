"""Offline SSE failure racing a just-completed socket operation.

Run python3 -B tts/extra/check_direct_cleanup.py from nx-eval. The control
race is runtime-dependent, so it is counted, not required on newer Python.
"""
import asyncio
import copy
import os
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import patch

import check_history_audio as h


class LateFailure(h.tx.HTTP):
    async def aiter_lines(self):
        async for line in super().aiter_lines():
            yield line
            if 'choices' in line:
                # Allow the direct consumer to start async socket work. The
                # mock signals immediately before that operation completes.
                await self.reached.wait()


def gateway(fixed):
    with tempfile.TemporaryDirectory(dir=h.HERE) as tmp:
        target=Path(tmp)/h.wiretest.GW
        target.parent.mkdir()
        target.write_text((h.BASE/h.wiretest.GW).read_text())
        for name in ['history_audio.patch']+(['direct_cleanup.patch'] if fixed else []):
            r=subprocess.run(['patch','-F','0','-p1','-i',str(h.HERE/name)],cwd=tmp,check=True,
                             capture_output=True,text=True)
            assert 'offset' not in r.stdout.lower() and 'fuzz' not in r.stdout.lower(),r.stdout
        compile(target.read_text(),str(target),'exec')
        cls=h.tx.gateway(target)
    cls.worker=staticmethod(h.wiretest.worker((h.BASE/h.wiretest.WORKER).read_text()))
    cls._spec_tts_loop.__globals__.update(np=h.wiretest.np,AdaptiveClauseSplitter=h.wiretest.Splitter,
                                          print=lambda *a,**k:None)
    return cls


async def race(cls,op,stream,case,kv,fixed):
    s=h.session(cls,stream,kv)
    previous=copy.deepcopy(s.history)
    s._client=LateFailure(stream)
    reached=s._client.reached=asyncio.Event()
    original=getattr(h.wiretest.Wire,op)
    before=set(asyncio.all_tasks())
    async def trigger(wire,*a):
        result=await original(wire,*a)
        reached.set()
        return result
    with patch.object(h.wiretest.Wire,op,trigger):
        task=asyncio.create_task(h.run_turn(s,'direct',case))
        _,pending=await asyncio.wait([task],timeout=1.0 if fixed else 0.15)
        if pending:
            # Inspect the live consumer before reaping it to avoid confusing
            # an HTTP error with a stalled loop, or leaking the control case.
            consumers=[t for t in asyncio.all_tasks()-before if 'tts_consumer' in t.get_coro().__qualname__]
            task.cancel()
        result,=await asyncio.gather(task,return_exceptions=True)
    assert reached.is_set() and isinstance(result,(ConnectionResetError,RuntimeError)),result
    assert str(result) in ('mock reset after delta','LLM stream ended before [DONE]','server failure'),result
    assert s.history==previous and not s.ws.finals and s._tts_inflight==0
    if kv: assert s._kv_id!='A' and s._kv_turn==0
    assert not (asyncio.all_tasks()-before),asyncio.all_tasks()-before
    if pending: assert len(consumers)==1
    if fixed:
        assert not pending and not s.ws.audio,(op,stream,case,kv,len(s.ws.audio))
        assert not any(e['type']=='tts_clause' for e in s.ws.events)
        s._client=h.tx.HTTP('ok')
        await h.turn(s,'direct','ok',h.NEXT)
        assert s.history[-2:]==[{'role':'user','content':h.NEXT},h.ANSWER]
        assert h.USER not in s._client.calls[0]['messages']
        if kv: assert s._client.calls[0]['kv_reset'] and s._client.calls[0]['kv_turn']==1
    return bool(pending),bool(s.ws.audio)


async def exercise():
    original=gateway(False)
    fixed=gateway(True)
    operations=('sock_connect','sock_sendall','sock_recv')
    controls=[await race(original,op,'reset','incomplete',True,False) for op in operations]
    print('Control delayed cleanup and late PCM by operation:',dict(zip(operations,controls)))
    n=0
    for op in operations:
        for stream in ('reset','error','eof_usage'):
            for case in ('ok','incomplete','empty'):
                for kv in (False,True):
                    await race(fixed,op,stream,case,kv,True)
                    n+=1
    print('Passed',n,'socket/SSE races and following turns; no leaked consumer, late PCM or stale KV')
    await h.matrix(fixed)
    await h.faults(fixed)


async def main():
    with patch.dict(os.environ,{**h.wiretest.ENV,'GW_HISTORY_TURNS':'16',h.wiretest.FLAG:'1',h.GATE:'1'},clear=True):
        await asyncio.wait_for(exercise(),timeout=35)


if __name__=='__main__': asyncio.run(main())
