"""Run from nx-eval with python3 -B dialogue/capability/test_capability.py --release.
Only temporary app copies under this folder are patched. No sockets or devices.
"""
import argparse
import asyncio
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASE = ROOT / 'apps/Dialog'
PATCH = HERE / 'no_tool.patch'
FLAG = 'GW_NO_TOOL_REPLY'
CONFIG = json.loads((ROOT / 'DialogW1.json').read_text())
sys.path[:0] = [str(ROOT), str(ROOT / 'tts/extra')]
import check_history_audio as history
from check_history_audio import tx, wiretest as fixture

EXAMPLES = {
    'light': ['请把客厅的灯打开。', '打开卧室灯', '帮我关一下灯', '麻烦你把厨房的灯关掉！',
              '请你关闭书房的台灯。', '开灯', '关灯。', '把灯打开吧', '请帮我开一下客厅的灯'],
    'alarm': ['请设个明天早上七点的闹钟。', '定闹钟', '为我设置一个06:30的闹钟',
              '请帮我设置明早七点的闹钟。', '明天七点半设一个闹钟', '把闹钟设置为八点十五分',
              '帮我定个早上六点的闹钟', '设置一个七点整的闹钟', '现在设闹钟'],
    'sms': ['给妈妈发一条短信。', '替我给小明发条短信', '请帮我发送短信给张老师',
            '发条短信给爸爸', '帮我发短信', '现在给13800000000发送短信', '麻烦给姐姐发短信！'],
}
OTHER = [
    '', '关', '我在开灯', '灯亮着', '能关灯吗', '你会打开灯么', '请把客厅的灯打开？',
    '给妈妈发短信?', '给谁发短信', '给妈妈发什么短信', '可不可以设闹钟', '关灯呢', '关灯好不好',
    '开灯的方法', '怎么打开卧室的灯', '怎样设置七点的闹钟', '如何发短信', '帮我写一条短信',
    '给爸爸拟一条短信', '写条短信给小明', '请起草一条提醒开灯的短信', '发短信给妈妈的步骤',
    '帮我给妈妈发条短信草稿', '帮我发短信说我一会到', '发短信给小明说“关灯”', '请发送短信：你好',
    '给妈妈发短信说不用了', '给妈妈发短信，内容是我到了', '请把“开灯”译成英文', '复述开灯',
    '照我说的念，给妈妈发短信', '重复一遍“设闹钟”', '“请把客厅的灯打开。”', '「开灯」',
    '“设置八点的闹钟”', '“给妈妈发短信”', '不要开灯', '请不要打开灯', '不开灯', '别发短信',
    '暂时不要设闹钟', '不需要你帮我定闹钟', '如果天黑就开灯', '有空再给妈妈发短信',
    '如果明天下雨就给我设七点闹钟', '天黑了就开灯', '开灯然后关灯', '打开客厅的灯和空调',
    '帮我关灯，再给妈妈发短信', '给妈妈发短信并设置闹钟', '设闹钟或者发短信', '先开灯',
    '关灯。开灯。', '开灯\n关灯', '打 开灯', '设置25:99的闹钟', '设置二十四点的闹钟',
    '播放音乐', '开空调', '请打开窗户', '帮我取消闹钟', '设置倒计时', '关灯了', '去开灯的人是谁',
]


def load(app):
    cls = tx.gateway(app / fixture.GW)
    env = cls.__init__.__globals__
    env.update(httpx=NS(AsyncClient=lambda **kw: tx.HTTP('ok'), Timeout=lambda *a, **kw: None),
               np=fixture.np, AdaptiveClauseSplitter=fixture.Splitter, print=lambda *a, **kw: None)
    cls.worker = staticmethod(fixture.worker((app / fixture.WORKER).read_text()))
    return cls


def new(cls, kv=True, **options):
    # Use the actual constructor and environment policy, then seed existing
    # cache/history like check_release's worker tests. No real network clients.
    s = cls(history.UI(), NS(hop_size=256), 'mock', 'mock', 'mock', **options)
    fixture_session = history.session(cls, 'ok', kv)
    fixture_session.history[0]['content'] = s.system_prompt
    s.__dict__.update(fixture_session.__dict__)
    s.emitted = []
    s._emit_metrics_jsonl = lambda m: s.emitted.append(dict(m))
    return s


def grammar(cls):
    route = new(cls)._no_tool
    for action, items in EXAMPLES.items():
        for text in items:
            result = route(text)
            assert result and result[0] == action and '无法' in result[1], (text, result)
            for variant in ('别' + text, '“' + text + '”', text.rstrip('。！') + '？',
                            '复述' + text, text + '然后关灯', '如果可以就' + text):
                assert route(variant) is None, variant
    for text in OTHER:
        assert route(text) is None, (text, route(text))
    count = sum(map(len, EXAMPLES.values()))
    print('Matched', count, 'direct commands. Passed', len(OTHER) + 6 * count, 'negative cases.')
    # Replay previously collected transcripts only, including the truncated ASR.
    refs = json.loads((ROOT / 'catalog.json').read_text())
    rows = [json.loads(line) for line in (ROOT / 'runs/refB-common/voice.jsonl').read_text().splitlines()]
    assert len(rows) == 25
    for src, pairs in [('catalog', [(r['id'], r['ref']) for r in refs]),
                       ('refB ASR', [(r['id'], t) for r in rows for t in r['asr']])]:
        matched = [(key, text) for key, text in pairs if route(text)]
        assert [key for key, _ in matched] == ['n02_short_command'], matched
        print(src, len(pairs), 'texts, only match', matched[0])


def stamped(s, action):
    final, = s.ws.finals
    assert not s._client.calls
    assert final['text'] == s._no_tool(s.last_text)[1]
    delta, = [e for e in s.ws.events if e['type'] == 'llm_delta']
    assert delta['delta'] == final['text']
    m = final['metrics']
    for event in [delta, final, m, *s.emitted, *(e for e in s.ws.events if e['type'] == 'metrics')]:
        assert event['reply_source'] == 'local_no_tool' and event['unavailable_action'] == action
        assert event['llm_generated'] is False and event['tool_executed'] is False
        assert 'llm_usage' not in event and event.get('llm_ttft_ms') is None
    assert s.emitted == [m] and m['clauses'] == 1
    assert [e['text'] for e in s.ws.events if e['type'] == 'tts_clause'] == [final['text']]
    return m


async def transactions(cls):
    n = 0
    for kv in (False, True):
        for action, items in EXAMPLES.items():
            user = {'role': 'user', 'content': items[0]}
            for case in ('ok', 'empty', 'incomplete', 'stall', 'exception', 'short_body'):
                for notice in ('0', '1'):
                    s = new(cls, kv)
                    s.last_text = user['content']
                    old = copy.deepcopy(s.history)
                    with patch.dict(os.environ, {history.GATE: notice}):
                        await history.turn(s, 'direct', case, s.last_text)
                    m = stamped(s, action)
                    if kv:
                        assert s._kv_id != 'A' and s._kv_turn == 0
                    if case == 'ok':
                        assert b''.join(s.ws.audio) == fixture.ALL
                        assert m['ttfa_ms'] is not None and m['tts_first_ms'] is not None
                        assert s.history == [old[0], *old[3:], user,
                                             {'role': 'assistant', 'content': s.ws.finals[0]['text']}]
                    else:
                        assert m['tts_failed_clauses' if case == 'empty' else 'tts_tail_cuts_clauses'] == 1
                        if notice == '1':
                            assert s.history == [old[0], *old[3:], user, history.NOTICE]
                            assert m['history_status'] == 'user_with_audio_notice'
                        else:
                            assert m['history_uncommitted'] and s.history == old
                    prev = list(s.history[-2:])
                    await history.turn(s, 'live', 'ok', history.NEXT)
                    req, = s._client.calls
                    assert req['messages'][-3:-1] == prev
                    if kv:
                        assert req['kv_reset'] and req['kv_turn'] == 1 and req['kv_session_id'] != 'A'
                    else:
                        assert 'kv_turn' not in req
                    n += 1
    print('Passed', n, 'worker and history cases with next-turn checks.')


async def failures(cls):
    text = EXAMPLES['light'][0]
    n = 0
    for case in ('ok', 'incomplete'):
        for fault in ('cancel', 'epoch', 'owner', 'key', 'final', 'pcm'):
            s = new(cls)
            old = copy.deepcopy(s.history)
            if fault in ('final', 'pcm'):
                if fault == 'final':
                    s.ws.fail = True
                else:
                    s.ws.send_bytes = AsyncMock(side_effect=ConnectionError('audio failed'))
                try:
                    await history.turn(s, 'direct', case, text)
                except ConnectionError as exc:
                    assert str(exc) in ('UI closed', 'local audio write failed'), exc
                else:
                    raise AssertionError('missing write error')
                assert not s.ws.finals
            else:
                s.ws.block = True
                task = asyncio.create_task(history.run_turn(s, 'direct', case, text))
                await asyncio.wait_for(s.ws.enter.wait(), timeout=2)
                assert s.history == old
                if fault == 'cancel':
                    s.epoch += 1
                    await s._cancel_active('client_barge_in')
                    assert task.cancelled() and not s.ws.finals
                else:
                    if fault == 'epoch':
                        s.epoch += 1
                    if fault == 'owner':
                        s._active_task = asyncio.current_task()
                    if fault == 'key':
                        s._kv_request()
                    s.ws.release.set()
                    await task
            assert s.history == old and not s._tts_inflight
            if fault == 'key':
                assert (s._kv_id, s._kv_turn) == ('A', 18)
            else:
                assert s._kv_id != 'A' and not s._kv_turn
            n += 1
    print('Passed', n, 'transport, cancellation, stale key/epoch/owner cases.')


async def gating(cls):
    for flag in (None, '0', 'true', 'yes', '1'):
        with patch.dict(os.environ, {}):
            if flag is None:
                os.environ.pop(FLAG, None)
            else:
                os.environ[FLAG] = flag
            for custom in (False, True):
                s = new(cls, **({'system_prompt': '有工具的自定义助手'} if custom else {}))
                enabled = flag == '1' and not custom
                assert bool(s._no_tool) == enabled
                assert s.system_prompt == ('有工具的自定义助手' if custom else CONFIG['GW_DIALOGUE_PROMPT'])
                s.last_text = EXAMPLES['sms'][0]
                if enabled:
                    await history.turn(s, 'direct', 'ok', s.last_text)
                    stamped(s, 'sms')
                else:
                    await history.turn(s, 'pre', 'ok', s.last_text)
                    assert len(s._client.calls) == 1 and s.ws.finals[0]['text'] == tx.ANSWER
                    assert 'reply_source' not in s.ws.finals[0]['metrics']
    for mode in ('direct', 'live', 'pre'):
        for text in ('请把客厅的灯打开？', '帮我写一条短信', '不要设闹钟', '如果下雨就开灯', '复述开灯'):
            s = new(cls)
            await history.turn(s, mode, 'ok', text)
            assert len(s._client.calls) == 1 and s.ws.finals[0]['text'] == tx.ANSWER
            assert 'reply_source' not in s.ws.finals[0]['metrics']
    print('Passed 10 flag/prompt combinations and 15 model pass-through turns.')


async def transitions(cls):
    # Drive the real final ASR/adoption path, both before and after shadow
    # completion. The normalized hash alone cannot distinguish these commands.
    n = 0
    for action, commands in EXAMPLES.items():
        cmd = commands[0]
        question = cmd.rstrip('。') + '？'
        for initial, final in ((cmd, cmd), (cmd, question), (question, cmd), (question, question),
                               (cmd, '不要' + cmd), ('“' + cmd + '”', cmd)):
            for buffered in (False, True):
                s = new(cls)
                old = copy.deepcopy(s.history)
                async def frames(clause, *args, **kwargs):
                    yield fixture.PFX if clause == tx.ANSWER else fixture.ALL
                s._tts_stream_clause = frames
                s._spec_asr_epoch = s.epoch
                s._spec_task = asyncio.get_running_loop().create_future()
                s._spec_task.set_result({'text': initial})
                s._maybe_start_spec_turn()
                spec = s._spec_turn
                assert (spec is None) == (initial == cmd), initial
                if spec and buffered:
                    await asyncio.gather(spec.llm_task, spec.tts_task)
                assert not s.ws.events and not s.ws.audio and s.history == old
                if initial == cmd:
                    assert not s._client.calls and (s._kv_id, s._kv_turn) == ('A', 16)
                s.epoch += 1
                if spec and final == cmd:
                    assert s._spec_adopt_ok(spec, final, s.epoch) == (False, 'local_no_tool')
                asr = asyncio.get_running_loop().create_future()
                asr.set_result({'text': final, 'asr_ms': 133.25})
                s._active_task = asyncio.current_task()
                await s._run_full_turn([], s.epoch, time.perf_counter() - .41, 'offline', asr, spec)
                assert s._spec_turn is None
                reply, = s.ws.finals
                m = reply['metrics']
                assert m['asr_ms'] == 133.25 and m['ttfa_ms'] >= 410, m
                if final == cmd:
                    assert m['reply_source'] == 'local_no_tool' and m['unavailable_action'] == action
                    assert 'llm_usage' not in m and m['llm_ttft_ms'] is None
                    assert b''.join(s.ws.audio) == fixture.ALL and s._kv_turn == 0
                    assert all(e.get('delta') != tx.ANSWER for e in s.ws.events)
                    assert m.get('spec_discard', 0) == int(bool(spec)) and not m.get('spec_adopt')
                    assert all(req['messages'][-1]['content'] == initial != final for req in s._client.calls)
                else:
                    assert reply['text'] == tx.ANSWER and 'reply_source' not in m
                    assert b''.join(s.ws.audio) == fixture.PFX
                    assert m.get('spec_adopt', 0) == int(initial == final)
                assert s.history[-2:] == [{'role': 'user', 'content': final},
                                         {'role': 'assistant', 'content': reply['text']}]
                n += 1
    print('Passed', n, 'live/buffered ASR transitions, no stale audio or text.')


async def exercise(cls):
    grammar(cls)
    await gating(cls)
    await transactions(cls)
    await failures(cls)
    await transitions(cls)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release', action='store_true', help='Also run unmodified check_release.suite on the copy')
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit('Assertions must be enabled')
    os.chdir(ROOT)
    before = (BASE / fixture.GW).read_bytes()
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        app = Path(tmp) / 'Dialog'
        shutil.copytree(BASE, app)
        result = subprocess.run(['patch', '-f', '-F', '0', '-p1', '-i', str(PATCH)], cwd=app,
                                capture_output=True, text=True, check=True)
        assert not any(x in (result.stdout + result.stderr).lower() for x in ('offset', 'fuzz'))
        cfg = {**CONFIG, FLAG: '1', 'APP_VARIANT': str(app)}
        with patch.dict(os.environ, {**fixture.ENV, **cfg, 'LLM_PID_FILE': ''}, clear=True):
            asyncio.run(asyncio.wait_for(exercise(load(app)), timeout=35))
        if args.release:
            import check_release
            arm = Path(tmp) / 'cap'
            arm.with_suffix('.json').write_text(json.dumps(cfg))
            check_release.suite(str(arm))
    assert (BASE / fixture.GW).read_bytes() == before
    print('PASS baseline sha256', hashlib.sha256(before).hexdigest())
    print('PASS patch sha256', hashlib.sha256(PATCH.read_bytes()).hexdigest())


if __name__ == '__main__':
    main()
