"""Exercise exactly url.patch on an isolated copy of the locked Noise26 splitter."""
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
GW = ROOT/'apps/Noise26/gateway'
BASE = GW/'clause_splitter.py'
PIN = 'b765ca699d96bb37bcae36bbdd1ba6f596ad283e60a9adc1f6c9b17196800d7e'
NOTICE = '链接请看屏幕。'


def load(p):
    ns = {}
    exec(compile(p.read_bytes(), str(p), 'exec'), ns)
    # Use the real text-only methods without importing workers or network services.
    tree = ast.parse((GW/'session_orchestrator.py').read_bytes())
    cls = next(c for c in tree.body if getattr(c, 'name', None) == 'VoiceSession')
    methods = '_make_clause_splitter _tts_sanitize_text _tts_clause_base _tts_robust_candidates _tts_robust_clean_text _tts_clause_candidates _tts_clause_text _tts_terminal_safe _tts_punct_clean'.split()
    cls.body = [f for f in cls.body if getattr(f, 'name', None) in methods]
    exec(compile(ast.Module(body=[cls], type_ignores=[]), 'gateway', 'exec'), ns)
    return ns['AdaptiveClauseSplitter'], ns['VoiceSession']()


def stream(splitter, deltas):
    chunks = [item for d in deltas for item in splitter.feed(d)]
    end = splitter.flush()
    if end:
        chunks.append(end)
    return [(str(c), c.needs_continuation) for c in chunks]


def compact(chunks):
    return re.sub(r'[\s，。！？,.:：；、;!?]', '', ''.join(v for v, _ in chunks))


class URL(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if hashlib.sha256(BASE.read_bytes()).hexdigest() != PIN:
            raise ValueError('Noise26 splitter changed, review patch')
        with tempfile.TemporaryDirectory(dir=HERE) as stage:
            target = Path(stage)/'gateway'/BASE.name
            target.parent.mkdir()
            shutil.copyfile(BASE, target)
            subprocess.run(['patch', '-F0', '-p1', '-i', str(HERE/'url.patch')], cwd=stage, check=True)
            if list(Path(stage).rglob('*.orig')) or list(Path(stage).rglob('*.rej')):
                raise ValueError('patch generated a reject or backup')
            cls.Old, cls.old = load(BASE)
            cls.New, cls.new = load(target)
        cls.rows = [json.loads(x) for x in (ROOT/'runs/warm17C-common/voice.jsonl').read_bytes().splitlines()]

    def setUp(self):
        cfg = dict(line.split('=', 1) for line in (ROOT/'B.env').read_text().splitlines() if line)
        cfg.update(json.loads((ROOT/'C11.json').read_bytes()), TTS_PUNCT_DEDUP='1', TTS_URL_NOTICE='1')
        env = patch.dict(os.environ, cfg, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def test_archive_ui_and_candidates(self):
        row = self.rows[1]
        parts = [e['delta'] for _, e in row['events'] if e['type'] == 'llm_delta']
        ui = ''.join(parts)
        self.assertIn('https://github.com/OpenBMB/', ui)
        old = stream(self.old._make_clause_splitter(), parts)
        # The original app is unpatched, so TTS_URL_NOTICE cannot affect it.
        self.assertEqual([v for v, _ in old], [e['text'] for _, e in row['events'] if e['type']=='tts_clause'])
        got = stream(self.new._make_clause_splitter(), parts)
        self.assertEqual(got, old[:3]+[('更多信息请访问，'+NOTICE, False)])
        self.assertEqual(''.join(parts), next(e['text'] for _, e in row['events'] if e['type']=='llm_final'))
        candidates = self.new._tts_robust_candidates(got[-1][0])
        self.assertTrue(candidates)
        for item in candidates:
            self.assertIn('链接请看屏幕', item)
            self.assertNotRegex(item, r'github|https|OpenBMB')

    def test_every_cut(self):
        for uri in ('https://github.com/OpenBMB/', 'HtTp://EXAMPLE.com:8000/a_(b)/d%20E?x=1&y=%E4%B8%AD#tag',
                    'HTTPS://[::1]:8848/x?a=b+c*2&foo=http://example.com', 'http://localhost/foo?x=1,2;3!',
                    'https://127.0.0.1:80/a?test=x#ok', 'https://xn--fiqs8s.example/a-b_1~test'):
            for before, after in [('', ''), ('详情请见', '然后继续。'), ('Visit ', ' for info.'), ('请访问（', '），结束。')]:
                text = before+uri+after
                expected = compact([(before.rstrip('（')+NOTICE+after.lstrip('）'), False)])
                for pos in range(len(text)+1):
                    got = stream(self.new._make_clause_splitter(), [text[:pos], '', text[pos:]])
                    self.assertEqual(compact(got), expected, (text, pos, got))
                    self.assertEqual(sum(NOTICE in v and not flag for v, flag in got), 1)

    def test_extreme_fragmentation(self):
        text = '看https://a.co/zz?q=7，或HTTP://b.example/user/8#list。Next 9:35。'
        for numbers in ('0', '1'):
            os.environ['TTS_PROTECT_NUMBERS'] = numbers
            for maximum in (1, 3, 5, 6, 9, 48):
                for width in (1, 2, 3, 7, 11, len(text)):
                    s = self.New(1, maximum, 1, maximum)
                    got = stream(s, [text[i:i+width] for i in range(0,len(text),width)])
                    self.assertEqual(compact(got), '看链接请看屏幕或链接请看屏幕Next935', got)
                    self.assertEqual(sum(NOTICE in v for v, _ in got), 2)

    def test_bounded_and_reusable(self):
        s = self.New()
        for ch in 'HTTPS://':
            self.assertEqual(s.feed(ch), [])
            self.assertLessEqual(len(s._url_pending), 8)
        self.assertEqual(s.feed('a'), [NOTICE])
        for _ in range(100):
            self.assertEqual(s.feed('/path?'+'x'*1024), [])
            self.assertEqual((s._url_pending, s.buf, s.boundaries), ('', '', []))
        self.assertEqual(s.flush(), '')
        self.assertEqual(s.flush(), '')
        self.assertEqual(compact(stream(s, ['后续普通消息。'])), '后续普通消息')

    def test_no_host_and_mismatches(self):
        for text in ('h','HT','htt','http','https:', 'http:/','https://', 'HTTP:// 继续', 'httpx://a', 'ftp://host/path', '非网址 hTtP 是协议。'):
            got = stream(self.New(), list(text))
            self.assertEqual(compact(got), compact([(text, False)]), got)
            self.assertFalse(any(NOTICE in v for v, _ in got))

    def test_numeric_cleaning(self):
        got = stream(self.new._make_clause_splitter(), list('价格为-3.14元，见https://a.co/zt?x=3*2。后续8*9和9:35。'))
        self.assertEqual(compact(got), '价格为-314元见链接请看屏幕后续8乘以9和935')
        for word in ['-3.14', '8乘以9', '9:35']:
            self.assertEqual(sum(word in v for v, _ in got), 1)

    def test_disabled_exact(self):
        for val in (None, '', 'true', '0', '01', ' 1'):
            if val is None:
                os.environ.pop('TTS_URL_NOTICE', None)
            else:
                os.environ['TTS_URL_NOTICE'] = val
            for row in self.rows:
                parts = [e['delta'] for _, e in row['events'] if e['type']=='llm_delta']
                a, b = self.old._make_clause_splitter(), self.new._make_clause_splitter()
                for d in parts+['', 'h', 'tt', 'ps:', '//', 'a.b']:
                    one, two = a.feed(d), b.feed(d)
                    self.assertEqual(one, two)
                    self.assertEqual([x.needs_continuation for x in one], [x.needs_continuation for x in two])
                self.assertEqual(a.flush(), b.flush())

    def test_other_common_unchanged(self):
        count = 0
        for row in self.rows:
            parts = [e['delta'] for _, e in row['events'] if e['type']=='llm_delta']
            if '://' not in ''.join(parts):
                count += 1
                self.assertEqual(stream(self.new._make_clause_splitter(), parts), stream(self.old._make_clause_splitter(), parts))
        self.assertEqual(count, 24)


if __name__ == '__main__':
    unittest.main(verbosity=2)
