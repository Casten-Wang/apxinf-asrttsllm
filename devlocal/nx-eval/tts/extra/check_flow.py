"""Offline H gateway regression test. No sockets, GPU, services or process signals."""
import ast
import asyncio
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
FILE = Path('gateway/session_orchestrator.py')
ORIGINAL = HERE.parents[1] / 'apps/H' / FILE


class Splitter:
    def __init__(self, **kwargs): pass
    def feed(self, text): return [text]
    def flush(self): return ''


class FakeStream:
    def __init__(self, clauses): self.clauses = clauses
    def stream(self, *args, **kwargs): return self
    async def __aenter__(self): return self
    async def __aexit__(self, *args): pass
    def raise_for_status(self): pass

    async def aiter_lines(self):
        for c in self.clauses:
            yield 'data: ' + json.dumps({'choices': [{'delta': {'content': c}}]})
        yield 'data: [DONE]'


def methods(src):
    # Only compile the actual session methods under test. Do not import the app.
    tree = ast.parse(src)
    compile(tree, str(FILE), 'exec')
    selected = {'_run_adopted_spec', '_spec_tts_loop', '_run_llm_and_tts', '_edge_prebuffer_pcm'}
    classes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
    session = classes['VoiceSession']
    session.body = [n for n in session.body if getattr(n, 'name', None) in selected]
    assert len(session.body) == len(selected)
    tree.body = ast.parse('from __future__ import annotations').body + [classes['SpecTurn'], session]
    env = dict(globals(), AdaptiveClauseSplitter=Splitter, _norm_hash=str, _norm_text=str,
               SPEC_S1_RUNNING=1, SPEC_S2_READY=2, SPEC_S3_ADOPTED=3, print=lambda *a, **k: None)
    exec(compile(tree, str(FILE), 'exec'), env)
    return env['SpecTurn'], env['VoiceSession']


async def replay(types, mode, durations, threshold=100):
    spec_class, session_class = types
    v = session_class()
    clauses = [f'测试{i}。' for i in range(len(durations))]
    s = spec_class(1, '问题', 1, [], None, time.perf_counter())
    events, audio, metrics, resumes = [], [], [], []
    # Each emitted packet has a unique marker, even for equal-sized packets.
    source = [[bytes([1 + i * 10 + j]) * (48 * ms) for j, ms in enumerate(row)]
              for i, row in enumerate(durations)]
    pos = [-1, 0]

    async def generate(text, epoch, idx, meta):
        pos[:] = [idx, 0]
        meta.update(failed=not source[idx], attempts=1 if source[idx] else 3)
        for pkt in source[idx]:
            pos[1] += len(pkt) // 48
            yield pkt

    async def send_audio(pcm, sr, epoch, idx):
        assert (sr, epoch) == (24000, 1)
        audio.append(pcm)
        events.append(('pcm', idx, len(pcm) // 48))

    async def send_json(payload):
        if payload['type'] == 'tts_clause':
            idx = payload['clause_idx']
            assert payload['failed'] == (not source[idx])
            assert payload['audio_ms'] == sum(durations[idx])
            events.append(('done', idx))
        if payload['type'] == 'metrics':
            metrics.append(payload)
            events.append(('metrics',))

    def pause():
        already = v._llm_paused
        v._llm_paused = True
        return not already

    def resume():
        if v._llm_paused:
            resumes.append(tuple(pos))
            v._llm_paused = False

    async def noop(*args): pass
    def ignore(*args): pass
    vars(v).update(epoch=1, history=[], _llm_paused=False, _llm_stop_only_first=False,
                   _llm_stop_hold_clause=True, llm_stop_path=True, _resume_audio_ms=125,
                   _edge_tts_prebuffer_ms=threshold, tts_stream_addr=True, tts_stream_sr=24000,
                   _spec_max_clauses=1, _spec_pcm_max_bytes=96000, _spec_turns_adopted=0,
                   _spec_turn=None, _trace=False, _clause_before_delta=True, _client=FakeStream(clauses),
                   _gw_llm_temperature=0, _gw_llm_top_k=0, _gw_llm_top_p=1,
                   _gw_llm_repetition_penalty=1, _kv_request=dict, llm_url='offline',
                   _trim_history=ignore, _next_metrics_seq=lambda: 1, _wait_tts_idle=noop,
                   _llm_watchdog_keepalive=noop, _refresh_llm_watchdog=ignore, _pause_llm=pause,
                   _resume_llm=resume, _set_state=noop, _set_state_nowait=ignore,
                   _spec_alive=lambda spec: True, _spec_metric_fields=lambda *args: {},
                   _tts_pcm_active_ms=lambda pcm, *args: len(pcm)/48, _tts_stream_clause=generate,
                   send_json=send_json, send_audio=send_audio, _emit_metrics_jsonl=lambda m: setattr(v, 'final', m))
    t0 = time.perf_counter()
    if mode == 'ordinary':
        await v._run_llm_and_tts('问题', 1, t0, 0)
    else:
        for clause in clauses:
            s.clause_q.put_nowait(clause)
        s.clause_q.put_nowait(None)
        async def adopt():
            await v._run_adopted_spec(s, '问题', 1, t0, 0, 0)
        if mode == 'buffered':
            # Finish exactly one clause before adoption, as with SPEC_MAX_CLAUSES=1.
            worker = asyncio.create_task(v._spec_tts_loop(s))
            while not s.clause_dones:
                if worker.done(): raise AssertionError(s.tts_error_pre)
                await asyncio.sleep(0)
            consumer = asyncio.create_task(adopt())
        else:
            consumer = asyncio.create_task(adopt())
            await s.adopt_event.wait()
            worker = asyncio.create_task(v._spec_tts_loop(s))
        await worker
        assert s.tts_error_pre is None
        # The last short clause must be flushed before LLM completion.
        s.out_q.put_nowait(('llm_done', ''.join(clauses)))
        await consumer
    assert not v._llm_paused
    assert b''.join(audio) == b''.join(pkt for row in source for pkt in row)
    assert v.final.get('tts_failed_clauses', 0) == sum(not row for row in durations)
    assert v.final['clauses'] == len(clauses)
    return events, metrics, resumes, v.final


def expected(durations, threshold):
    out = []
    started = False
    for idx, row in enumerate(durations):
        queued = 0
        for i, ms in enumerate(row):
            queued += ms
            if started or queued >= threshold or i == len(row) - 1:
                out.append(('pcm', idx, queued))
                queued = 0
                if not started:
                    out.append(('metrics',))
                    started = True
        out.append(('done', idx))
    return out


async def check(before, after):
    count = regressions = 0
    for mode in ('ordinary', 'live', 'buffered'):
        for rows in ([[65]], [[65], [150]], [[], [65, 240], [65, 240]], [[], [], [65]],
                     [[], []], [[150, 240], [65, 240]], [[65, 35, 25], [65]]):
            for threshold in (100, 0):
                ref = expected(rows, threshold)
                old = await replay(before, mode, rows, threshold)
                events, metrics, resumes, final = await replay(after, mode, rows, threshold)
                assert events == ref, (mode, rows, threshold, events, ref)
                assert len(metrics) == int(any(rows))
                for key in ('ttfa_ms', 'tts_first_ms'):
                    assert (final[key] is not None) == any(rows)
                    if metrics: assert metrics[0][key] == final[key]
                assert resumes == old[2], (mode, rows, resumes, old[2])
                if rows[0] == [150, 240]: assert resumes[0] == (0, 150)
                regressions += old[0] != ref
                count += 1
    assert regressions > 0
    print(f'Passed {count} H flow cases, reproduced {regressions} old event-sequence failures. PCM exact, resume positions unchanged.')


def main():
    src = ORIGINAL.read_text()
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        dst = Path(tmp) / FILE
        dst.parent.mkdir()
        dst.write_text(src)
        subprocess.run(['patch', '-F', '0', '-p1', '-i', str(HERE / 'flow.patch')], cwd=tmp, check=True)
        patched = dst.read_text()
    with patch.dict(os.environ, {'TTS_ROBUST_STREAM': '1'}):
        async def run(): await asyncio.wait_for(check(methods(src), methods(patched)), timeout=5)
        asyncio.run(run())
    assert ORIGINAL.read_text() == src


if __name__ == '__main__':
    main()
