#!/usr/bin/env python3
"""Offline J/JK history and cache transaction regression. No sockets or GPU.

Run python3 -B llm/test_turn_commit.py from nx-eval. Applies changes only in a
new temporary directory under llm, using the exported J gateway as the base.
"""
import ast
import asyncio
import copy
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from unittest.mock import AsyncMock

HERE = Path(__file__).resolve().parent
SOURCE = Path('gateway/session_orchestrator.py')
QUESTION = '新的问题'
ANSWER = '猕猴桃。'


class Split:
    def __init__(self, **kw): pass
    def feed(self, text): return []
    def flush(self): return None


class HTTP:
    def __init__(self, mode):
        self.mode = mode
        self.started = asyncio.Event()
        self.calls = []

    def stream(self, *args, **kw):
        self.calls.append(copy.deepcopy(kw['json']))
        return self

    async def __aenter__(self): return self
    async def __aexit__(self, *args): pass
    def raise_for_status(self): pass

    async def aiter_lines(self):
        if self.mode != 'empty':
            yield 'data: ' + json.dumps({'choices': [{'delta': {'content': ANSWER}}]})
        self.started.set()
        if self.mode == 'cancel':
            await asyncio.Event().wait()
        if self.mode == 'reset':
            raise ConnectionResetError('mock reset after delta')
        if self.mode == 'error':
            yield 'data: {"error": "server failure"}'
            return
        if self.mode == 'eof': return
        if self.mode != 'no_usage':
            yield 'data: {"usage": {"kv_hit": true, "prompt_tokens": 201, "completion_tokens": 4}}'
        if self.mode != 'eof_usage': yield 'data: [DONE]'


async def tts(spec):
    if spec.live:
        await spec.out_q.put(('tts_done',))
    else:
        spec.tts_done_pre = True


def gateway(source):
    # Leave the gateway methods intact. Skip unavailable model and web imports.
    tree = ast.parse(source.read_text())
    skip = {'numpy', 'httpx', 'fastapi', 'clause_splitter', 'turn_detector'}
    tree.body = [node for node in tree.body if not isinstance(node, (ast.Import, ast.ImportFrom))
                 or (node.module if isinstance(node, ast.ImportFrom) else node.names[0].name) not in skip]
    ns = {'AdaptiveClauseSplitter': Split}
    exec(compile(tree, str(source), 'exec'), ns)
    return ns['VoiceSession']


def make_session(V, mode, kv, sid='A'):
    s = V.__new__(V)
    history = [dict(role='system', content='system')]
    for i in range(16):
        history.extend([dict(role='user', content=f'问{i}'), dict(role='assistant', content=f'答{i}')])
    s.__dict__.update(_spec_turn_enabled=True, _spec_turn=None, _active_task=None,
        state='listening', epoch=16, _tts_inflight=0, _silence_frames=12,
        _spec_turn_min_silence=8, history=history, _spec_seq=0, _spec_turns_attempted=0,
        _spec_turns_adopted=0, _make_clause_splitter=Split, _spec_tts_loop=tts,
        _bg_tasks=set(), _trace=False, _use_kv=kv, _kv_id=sid, _kv_turn=16,
        _gw_llm_temperature=0, _gw_llm_top_p=1, _gw_llm_top_k=1,
        _gw_llm_repetition_penalty=1, llm_url='mock', _client=HTTP(mode),
        _clause_before_delta=True, _metrics_seq=0, _edge_tts_prebuffer_ms=100,
        send_json=AsyncMock(), _set_state=AsyncMock(), _emit_metrics_jsonl=lambda m: None,
        _resume_llm=lambda: None)
    return s


async def start(s, path):
    if path == 'direct':
        s.epoch += 1
        coro = s._run_llm_and_tts(QUESTION, s.epoch, time.perf_counter(), 0)
    else:
        s._spec_asr_epoch = s.epoch
        s._spec_task = asyncio.get_running_loop().create_future()
        s._spec_task.set_result(dict(text=QUESTION))
        s._maybe_start_spec_turn()
        spec = s._spec_turn
        assert spec is not None
        if path == 'pre':
            await asyncio.gather(spec.llm_task, spec.tts_task)
        s.epoch += 1
        await s._cancel_active('new_turn', keep_spec=spec)
        # Match _run_audio_turn: admission and the flip to live are synchronous.
        # The simulated active task owns both, before unblocking the SSE producer.
        ok, reason = s._spec_adopt_ok(spec, QUESTION, s.epoch)
        if not ok:
            assert reason == 'pre_error', reason
            await s._drop_spec_turn(spec, 'discard:pre_error')
            return
        coro = s._run_adopted_spec(spec, QUESTION, s.epoch, time.perf_counter(), 0, 0)
    s._active_task = asyncio.current_task()
    try:
        await coro
    except (ConnectionResetError, RuntimeError) as exc:
        assert str(exc) in {'mock reset after delta', 'server failure',
                            'LLM stream ended before KV usage', 'LLM stream ended before [DONE]'}, exc


async def replay(s, path):
    task = asyncio.create_task(start(s, path))
    if s._client.mode == 'cancel':
        await s._client.started.wait()
        s.epoch += 1
        await s._cancel_active('client_barge_in')
        assert task.cancelled()
    else:
        await task


async def exercise(V, patched):
    n = 0
    violations = []
    for kv in (False, True):
        for path in ('direct', 'live', 'pre'):
            for mode in ('ok', 'reset', 'error', 'eof', 'eof_usage', 'empty', 'no_usage', 'cancel'):
                if mode == 'cancel' and path == 'pre': continue
                s = make_session(V, mode, kv)
                before = copy.deepcopy(s.history)
                await asyncio.wait_for(replay(s, path), 2)
                n += 1
                details = (kv, path, mode)
                success = mode == 'ok' or (mode == 'no_usage' and not kv)
                prompt = [before[0], *before[3:], dict(role='user', content=QUESTION)]
                assert s._client.calls[-1]['messages'] == prompt, details
                expected = prompt + [dict(role='assistant', content=ANSWER)] if success else before
                finals = [c.args[0]['text'] for c in s.send_json.call_args_list if c.args[0]['type'] == 'llm_final']
                if s.history != expected or finals != ([ANSWER] if success else []):
                    violations.append(details)
                if patched:
                    assert s.history == expected and len(finals) == int(success), details
                    if kv and success:
                        assert (s._kv_id, s._kv_turn) == ('A', 17), details
                    elif kv:
                        assert s._kv_id != 'A' and s._kv_turn == 0, details
                        s._client = HTTP('ok')
                        await asyncio.wait_for(replay(s, 'direct'), 2)
                        req = s._client.calls[-1]
                        assert req['kv_reset'] and req['kv_turn'] == 1 and req['messages'] == prompt
                    assert s._spec_turn is None, details
    if not patched:
        for case in ((False, 'direct', 'eof'), (True, 'live', 'cancel'), (True, 'direct', 'reset')):
            assert case in violations, case
        print(f'Original J/JK: {len(violations)} of {n} cases leaked history or published a partial reply')
        return
    a, b = make_session(V, 'cancel', True), make_session(V, 'ok', True, sid='B')
    before = copy.deepcopy(a.history)
    await asyncio.wait_for(asyncio.gather(replay(a, 'live'), replay(b, 'direct')), 2)
    assert a.history == before and a._kv_id != 'A' and b._kv_id == 'B' and b._kv_turn == 17
    assert b.history[-1]['content'] == ANSWER
    b._abort_kv_request({'kv_session_id': 'B', 'kv_turn': 16})
    b._abort_kv_request({'kv_session_id': 'A', 'kv_turn': 17})
    assert (b._kv_id, b._kv_turn) == ('B', 17)
    print(f'Patched J/JK: PASS {n} scenarios, keyed retries, two concurrent sessions, stale cleanup')


def main():
    os.environ['GW_HISTORY_TURNS'] = '16'
    source = HERE.parent / 'apps/J' / SOURCE
    asyncio.run(exercise(gateway(source), False))
    with tempfile.TemporaryDirectory(dir=HERE) as work:
        target = Path(work) / SOURCE
        target.parent.mkdir()
        target.write_bytes(source.read_bytes())
        subprocess.run(['patch', '-p1', '-f', '-F', '0'], cwd=work,
                       input=(HERE / 'gateway_turn_commit.patch').read_bytes(), check=True)
        asyncio.run(exercise(gateway(target), True))


if __name__ == '__main__': main()
