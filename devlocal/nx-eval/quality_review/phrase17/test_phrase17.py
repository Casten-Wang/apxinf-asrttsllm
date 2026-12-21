"""Run without optimization. No model, accelerator, network, downloaded dictionary or ASR."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch
import json
import os
import random
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build as b
sys.path.insert(0, str(b.ROOT))
import test_numeric


def load(app):
    d = {}
    exec(compile((app / b.FILE).read_text(), str(b.FILE), 'exec'), d)
    return d['AdaptiveClauseSplitter']


def pieces(cls, seq, **kwargs):
    s = cls(3, 6, 8, 48, **kwargs)
    out = []
    for i, x in enumerate(seq, 1):
        out.extend((i, str(c), c.needs_continuation) for c in s.feed(x))
    tail = s.flush()
    if tail:
        out.append((len(seq)+1, str(tail), False))
    return out


class PhraseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cm = b.candidate()
        cls.app = cm.__enter__()
        cls.addClassCleanup(cm.__exit__, None, None, None)
        cls.old = load(b.BASE)
        cls.new = load(cls.app)

    def setUp(self):
        env = patch.dict(os.environ, {b.FLAG: '1', 'TTS_PROTECT_NUMBERS': '1',
                                      'CLAUSE_NEXT_SOFT_MIN_CHARS': '9'}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def test_switch_and_non_target_modes(self):
        for seq in [('大家', '都', '在', '学', '数', '学', '。'), tuple('我喜欢苹果香蕉。'), tuple('七减三等于四。')]:
            for value in ['0', 'true', '']:
                with patch.dict(os.environ, {b.FLAG: value}):
                    self.assertEqual(pieces(self.old, seq), pieces(self.new, seq))
            for kwargs in [dict(punct_only=True), dict(avoid_dangling=False)]:
                self.assertEqual(pieces(self.old, seq, **kwargs), pieces(self.new, seq, **kwargs))

    def test_punctuation_followups_flush(self):
        for seq in [tuple('先坐好，接下来我将介绍一段特别长而且有很多停顿的文字。'),
                    ('顶', '级', '！', '中文的语言结构很有趣。'), ('好', '的'), ('再见。',), ()]:
            self.assertEqual(pieces(self.old, seq), pieces(self.new, seq))
        seq = tuple('大家来做运动。')
        self.assertTrue(pieces(self.old, seq)[0][2])
        self.assertEqual(pieces(self.new, seq), [(7, '大家来做运动。', False)])
        self.assertEqual(pieces(self.new, seq[:-1]), [(7, '大家来做运动', False)])

    def test_two_character_words(self):
        seq = ('正在', '为', '大家', '介绍', '算法。')
        self.assertEqual(pieces(self.new, seq)[0], (4, '正在为大家介绍', True))
        for text, word in [('我喜欢苹果香蕉。', '香蕉'), ('我想学习游泳技巧。', '技巧'), ('请欣赏古典音乐。', '音乐')]:
            self.assertIn(word, next(c for i,c,h in pieces(self.new, tuple(text)) if word in c))

    def test_introduced_names_and_numerals(self):
        for text, token in [('主角名叫夏子安。', '夏子安'), ('书目是《星际穿越》。', '《星际穿越》'),
                            ('我们将前往玉泉山。', '玉泉山'), ('演讲人叫欧阳楠。', '欧阳楠'),
                            ('预约时间是十二点半。', '十二点半'), ('确认订购三十五公斤米。', '三十五公斤'),
                            ('这是第二十一届。', '第二十一'), ('现在是二零二六年。', '二零二六年')]:
            for width in [1, 2, 3, 4, 7, 100]:
                seq = [text[i:i+width] for i in range(0, len(text), width)]
                out = pieces(self.new, seq)
                self.assertEqual(sum(token in c for i,c,h in out), 1, (seq, out))

    def test_completion_bound_and_content_conservation(self):
        rng = random.Random(7612)
        for _ in range(600):
            text = ''.join(rng.choices('山川风物百千万一人世甲乙丙丁我从他请离开你看着《》叫名为', k=rng.randint(9, 150)))
            seq = []
            while text:
                n = rng.randint(1, 4)
                seq.append(text[:n])
                text = text[n:]
            a, z = pieces(self.old, seq), pieces(self.new, seq)
            self.assertLessEqual(z[0][0], a[0][0]+2)
            self.assertLessEqual(len(z[0][1]), 8)
            self.assertEqual(''.join(c for i,c,h in z).replace('》',''), ''.join(seq).replace('》',''))
            self.assertFalse(any(not c.strip() for i,c,h in z))

    def test_operators_and_signs(self):
        for expr, phrase in [('3*8', '3乘以8'), ('-4.5>=-7', '-4.5大于等于-7'), ('33% > 12%', '33%大于12%')]:
            for prefix in ['', '统计显示', '最新结果约为', '开始计算第一项']:
                for width in range(1, 10):
                    text = prefix + expr + '。'
                    seq = [text[i:i+width] for i in range(0, len(text), width)]
                    out = pieces(self.new, seq)
                    self.assertEqual(sum(phrase in c for i,c,h in out), 1, (seq, out))

    def test_existing_c11_numeric_end_to_end(self):
        self.assertTrue(__debug__)
        original = test_numeric.Path
        def redirect(name):
            if name == 'apps':
                return self.app.parent
            return b.ROOT / name
        # The existing fixture reads apps/Interrupt. Remap in memory only.
        def mapped(name):
            return self.app if name == 'apps/Interrupt' else redirect(name)
        class Proxy:
            def __truediv__(self, name):
                return mapped('apps/'+name)
        def resolve(name):
            return Proxy() if name == 'apps' else redirect(name)
        buf = StringIO()
        with patch.object(test_numeric, 'Path', resolve), redirect_stdout(buf):
            real_load = test_numeric.load
            def enabled(arm):
                session, env = real_load(arm)
                env[b.FLAG] = '1'
                return session, env
            with patch.object(test_numeric, 'load', enabled):
                test_numeric.check('C11')
        self.assertIn('PASS C11 896 streams', buf.getvalue())
        self.assertIs(test_numeric.Path, original)


class ReplayTests(unittest.TestCase):
    def test_exclusions_and_timestamps(self):
        import replay
        d = dict(type='llm_delta', epoch=9, delta='你好')
        f = dict(type='llm_final', epoch=9, text='你好')
        base = dict(events=[(10,d),(20,f)],reply='你好')
        self.assertFalse(replay.reason(base))
        for kv in [dict(events=[]),dict(multi_epoch=True),dict(error='lost'),
                   dict(group='interrupt'),dict(metrics={'llm_generated':False}),
                   dict(events=[(10,d),(20,dict(f,epoch=8))]),dict(reply='不符'),
                   dict(events=[(float('nan'),d),(20,f)])]:
            self.assertTrue(replay.reason({**base,**kv}))
        s = replay.session(b.BASE)
        with patch.dict(os.environ,replay.ENV,clear=True):
            result = replay.row(base,s,s)
        self.assertIsNone(result['raw_delta_ms'])
        self.assertTrue(result['base'][0]['flush'])

    def test_paired_archive_and_review_coverage(self):
        import replay
        hashes, rows = replay.compare()
        valid = replay.annotate(rows)
        self.assertEqual((len(hashes),len(rows),len(valid),len({r['reply'] for r in valid})),(9,106,80,36))
        reviews = json.loads(replay.REVIEW.read_text())
        self.assertEqual({r['review_key'] for r in valid if r['changed']},set(reviews))
        actual = [r for r in valid if r['label']=='fitC11v13']
        self.assertEqual(len(actual),3)
        for r in actual:
            self.assertEqual([c['text'] for c in r['base']],r['archive_clauses'])
        for r in rows:
            self.assertEqual(replay.format_row(r).count('|'),8)
        for r in valid:
            self.assertIn(r['added'],(0,1))
            self.assertEqual(r['raw_delta_ms'] is None,r['base'][0]['flush'] or r['candidate'][0]['flush'])


if __name__ == '__main__':
    unittest.main()
