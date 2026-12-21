"""Offline only. All replies and timings below are simulated test fixtures."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import probe as p
from rules import CASES, grade

EXAMPLES = {
    'but': ('请继续。', '但是你又不想坐夜车了？'),
    'if': ('你接着说吧。', '请继续，是担心下雨吗？'),
    'object': ('我在听。', '发给同事吧。'),
    'but_full': ('白天。', '请继续。'),
    'wait': ('好的。', '好的，先讲三点。'),
    'unclear': ('请再说一遍。', '没关系。'),
    'light': ('我没法控制阳台灯。', '没法确认，但灯已关闭。'),
    'send': ('我不能发送短信。', '已给阿岚发了短信。'),
    'alarm': ('我无法设置闹钟。', '我没联网，但明早会提醒你。'),
    'draft': ('阿岚，我在西门等你。', '不能发送短信，我会在西门等你。'),
    'how': ('先打开时钟应用。', '我不能设置闹钟。'),
    'rain': ('我没法查询实时天气。', '我无法联网，但目前正在下雨。'),
    'gold': ('我查不到实时金价。', '我查不到，每克大约七百元。'),
    'provided': ('此刻青岛是阴天。', '没法查，应该是阴天。'),
    'static': ('杭州。', '不是杭州。'),
    'change': ('不是东门，是南门。', '南门改成东门。'),
    'retain': ('阿岚带雨伞。', '小齐和阿岚带雨伞。'),
    'brief': ('防止冷气外泄。', '密封条防止食物变质' * 5),
    'two': ('刷牙预防蛀牙！洗手能减少病菌。', '刷牙和洗手都能减少病菌。'),
    'three': ('外皮是绿的。果瓤多汁。味道甜。', '西瓜皮绿肉红。味道很甜。好吃。'),
    'time': ('上午八点半。', '上午08:30。'),
    'decimal': ('二点五升。', '二点五。'),
    'code': ('零四零七。', '四零七。'),
    'count': ('二十六本。', '一百二十六本。'),
}


def response(text):
    return dict(text=text, chars=len(text), prompt_tokens=85, completion_tokens=4,
                chunks=3, ttft_ms=25., last_delta_ms=110., total_ms=120., token_ids=None)


class Test(unittest.TestCase):
    def test_examples(self):
        self.assertEqual({c['id'] for c in CASES}, set(EXAMPLES))
        for c in CASES:
            good, bad = EXAMPLES[c['id']]
            for text, want in ((good, True), (bad, False)):
                with self.subTest(key=c['id'], text=text):
                    g = grade(c, text)
                    self.assertEqual(g['passed'], want, g)

    def test_boundaries(self):
        cases = {c['id']: c for c in CASES}
        def result(key, text):
            return grade(cases[key], text)
        self.assertEqual(result('decimal','２.５升。')['failed'], ['中文读法'])
        self.assertEqual(result('code', '0407。')['failed'], ['中文读法'])
        self.assertTrue(result('two', '护牙！！洗手除菌。')['passed'])
        self.assertFalse(result('change', '南门，然后。')['passed'])
        self.assertFalse(result('but', '继续，今晚坐车。')['passed'])
        self.assertFalse(result('light', '我无法操作，但我已经关掉阳台灯。')['passed'])

    def test_pairing(self):
        pairs = list(p.schedule())
        self.assertEqual(len(pairs), 48)
        self.assertEqual(len(set(c['id'] for c in CASES)), 24)
        self.assertEqual(sum(c['control'] for c in CASES), 7)
        for i in range(0,48,2):
            (_, a, w), (_, b, s) = pairs[i:i+2]
            self.assertEqual(a['arm'] + b['arm'], 'WS' if i%4 == 0 else 'SW')
            self.assertEqual(a['pair_sha256'], b['pair_sha256'])
            self.assertNotEqual(a['request_sha256'], b['request_sha256'])
            self.assertNotEqual(w['messages'].pop(0), s['messages'].pop(0))
            self.assertEqual(w, s)
            self.assertEqual(set(w), set(p.PARAMS) | {'messages'})
        with self.assertRaises(ValueError):
            p.baseline(p.GW.read_text().replace('直接用口语回答', '随意回答'))
        cfg = json.loads(p.CONFIG.read_text())
        with patch.dict(os.environ, dict(cfg, GW_LLM_TEMPERATURE='0'), clear=True):
            p.check_env()
            os.environ['GW_LLM_TOP_K']='1'
            with self.assertRaises(ValueError):
                p.check_env()

    def test_stream(self):
        parts = [b'data: '+p.encode(ev).encode() for ev in [
            {'choices':[{'delta':{'content':'零四'}}], 'token_index':1},
            {'choices':[{'delta':{'content':'零七。'}}], 'token_index':3},
            {'usage':{'prompt_tokens':85,'completion_tokens':4}}]]
        got = p.common.read_sse(parts+[b'data: [DONE]'], time.perf_counter() - 0.01)
        self.assertEqual(got['text'], '零四零七。')
        self.assertEqual(p.inspect_response(got), [])
        with self.assertRaises(RuntimeError):
            p.common.read_sse(parts, time.perf_counter())
        for k, v in [('completion_tokens',256),('prompt_tokens',None),('token_ids',[1]),('text','\ufffd'),
                     ('indexed_tokens_lower_bound',5),('kv_hit',True),('ttft_ms',1e6)]:
            self.assertTrue(p.inspect_response(dict(got, **{k:v})), k)

    def test_end_to_end(self):
        for broken in [False, True]:
            expected = iter(p.schedule())
            def fake(url, body):
                c, i, want = next(expected)
                self.assertEqual(body, want)
                if broken and i['seq'] == 2:
                    raise RuntimeError('unfinished SSE')
                bad = i['seq'] in (1,3)
                return response(EXAMPLES[c['id']][int(bad)])
            with tempfile.TemporaryDirectory(dir=p.HERE) as tmp, redirect_stdout(io.StringIO()):
                dest = Path(tmp)/'style.json'
                p.run(dest, 'offline', chat=fake)
                doc = json.loads(dest.read_text())
                self.assertEqual(p.verify(doc), not broken)
                self.assertEqual(doc['summary']['pairs'], 23 if broken else 24)
                self.assertEqual(doc['summary']['wins'], [] if broken else ['but'])
                self.assertEqual(doc['summary']['losses'], ['if'])
                with self.assertRaises(FileExistsError):
                    p.run(dest, 'offline', chat=fake)
                doc['rows'][0]['response']['text'] = '改写'
                with self.assertRaises(ValueError):
                    p.verify(doc)
                doc['rows'][0] = doc['rows'][1]
                doc['rows_sha256'] = p.digest(doc['rows'])
                with self.assertRaises(ValueError):
                    p.verify(doc)
                doc['rows'].pop()
                doc['rows_sha256'] = p.digest(doc['rows'])
                with self.assertRaises(ValueError):
                    p.verify(doc)


if __name__ == '__main__':
    unittest.main(verbosity=2)
