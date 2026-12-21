"""Offline replay of the patch with the actual Edge28 splitter and gateway text paths."""
import ast
import collections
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
GW = ROOT/'apps/Edge28/gateway'
PINS = {'clause_splitter.py': 'd73959be3da7c4978f4927d7517ec4b239526ecb8cf74829fc6efeb51e71f709',
        'session_orchestrator.py': '4c208f6f06677a22725aa469d8ad461b3050d34d3f3d070f6a6156b8003ce37f'}
FLAG = 'TTS_SPEAK_CONTEXT'
CFG = dict(line.split('=', 1) for line in (ROOT/'B.env').read_text().splitlines() if line)
CFG.update(json.loads((ROOT/'E28.json').read_text()))
CFG = {k: v for k, v in CFG.items() if k.startswith(('TTS_', 'CLAUSE_')) and 'DIR' not in k}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(gateway):
    # No imports of the network/worker stack. Compile the whole files for syntax,
    # then extract both original factory expressions and the real text methods.
    src = gateway/'clause_splitter.py'
    ns = {}
    exec(compile(src.read_bytes(), str(src), 'exec'), ns)
    path = gateway/'session_orchestrator.py'
    compile(path.read_bytes(), str(path), 'exec')
    tree = ast.parse(path.read_bytes())
    keep = [n for n in tree.body if isinstance(n, ast.ImportFrom) and n.module == '__future__'
            or isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', '') == '_CALC_DIGITS'
            or getattr(n, 'name', '') == '_calc_spoken']
    cls = next(n for n in tree.body if getattr(n, 'name', '') == 'VoiceSession')
    factories = [n for n in ast.walk(cls) if isinstance(n, ast.Call) and getattr(n.func, 'id', '') == 'AdaptiveClauseSplitter']
    if len(factories) != 2 or ast.dump(factories[0]) != ast.dump(factories[1]):
        raise AssertionError('normal and speculative splitter settings differ')
    names = ('_make_clause_splitter _tts_clause_text _tts_clause_base _tts_sanitize_text '
             '_tts_clause_candidates _tts_punct_clean _tts_robust_clean_text _tts_robust_candidates _tts_terminal_safe').split()
    cls.body = [n for n in cls.body if getattr(n, 'name', '') in names]
    exec(compile(ast.Module(body=keep + [cls], type_ignores=[]), str(path), 'exec'), ns)
    return ns['VoiceSession']()


def replay(session, parts):
    splitter = session._make_clause_splitter()
    def record(i, c):
        return dict(step=i, ui=str(c), cont=c.needs_continuation, spoken=str(getattr(c, 'spoken', c)),
                    http=session._tts_clause_text(c), normal=session._tts_clause_candidates(c),
                    robust=session._tts_robust_candidates(c))
    rows = [record(i, c) for i, part in enumerate(parts, 1) for c in splitter.feed(part)]
    tail = splitter.finish() if hasattr(splitter, 'finish') else [splitter.flush()]
    rows.extend(record(len(parts)+1, c) for c in tail if c)
    if splitter.flush() or splitter.buf or splitter.boundaries:
        raise AssertionError('uncleared buffer')
    return rows


def views(rows):
    return [(r['ui'], r['cont']) for r in rows]


def compact(rows, key):
    return re.sub(r'[，。！？,!?;； ]', '', ''.join(r[key] for r in rows))


def cuts(text):
    yield list(text)
    yield [text]
    for i in range(1, len(text)):
        yield [text[:i], '', text[i:]]


GOOD = {
    '请在9:35出发。': '请在九点三十五分出发。', '请在9:35出发': '请在九点三十五分出发',
    '现在是9:35。': '现在是九点三十五分。', '当前时间是15:30，下午再见。': '当前时间是十五点三十分，下午再见。',
    '明早9:35见。': '明早九点三十五分见。', '北京时间：23：59。': '北京时间：二十三点五十九分。',
    '今天上午09:05出发。': '今天上午九点零五分出发。', '凌晨0:00。': '凌晨零点整。',
    '请在 10:01 开会！': '请在 十点零一分 开会！', '明天8:45上课。': '明天八点四十五分上课。',
    '你好，当前时间是15:30，下午再见。': '你好，当前时间是十五点三十分，下午再见。',
    '气温-5度。': '气温零下五度。', '气温是-5度': '气温是零下五度', '气温是-5度。': '气温是零下五度。',
    '气温 -5℃。': '气温 零下五度。', '气温 -5度。': '气温 零下五度。', '今天气温是-5度。': '今天气温是零下五度。',
    '气温：-5度。': '气温：零下五度。', '室外温度为−5℃，注意保暖。': '室外温度为零下五度，注意保暖。',
    '-5℃，请保暖。': '零下五度，请保暖。', '气温-12.5度。': '气温零下十二点五度。',
    '气温是-0.05℃。': '气温是零下零点零五度。', '气温是-5度左右。': '气温是零下五度左右。',
    '你好，气温大约是-12.5℃，今天很冷。': '你好，气温大约是零下十二点五度，今天很冷。',
    '现在是9:35，气温是-5度。': '现在是九点三十五分，气温是零下五度。',
}
BAD = [
    '9:35。',
    '2:1。',
    '比分是9:35。',
    '今天的比分是2:1。',
    '比值为9:35。',
    '长宽比9:35。',
    '比例9:35。',
    '编号9:35。',
    '编号为现在是9:35。',
    '视频进度9:35。',
    '用时9:35。',
    '时长9:35。',
    '倒计时9:35。',
    '请在9:35内完成。',
    '请在9:35后出发。',
    '请在9:35分钟后出发。',
    '请在9:35。',
    '现在是9:35秒。',
    '现在是9:35:15。',
    '现在是9:35.20。',
    '现在是9:035。',
    '现在是9:350。',
    '现在是09:5。',
    '现在是24:00。',
    '现在是23:60。',
    '现在是-9:35。',
    '现在是9:35-10:15。',
    '现在是9:35 至 10:35。',
    '请在9:35到10:30出发。',
    '请在9:35出发+1。',
    '请在9:35出发编号。',
    '现在是9:35/2。',
    '现在是9:35=2:3。',
    '时间戳A9:35。',
    'http://a:9:35/。',
    'https://a:9:35/。',
    '`请在9:35出发。`',
    '**请在9:35出发。**',
    '# 现在是9:35。',
    '> 现在是9:35。',
    '[现在是9:35。](http://a.com)',
    '- 现在是9:35。',
    '1. 现在是9:35。',
    '```\n现在是9:35。\n```',
    '-5度，出门记得保暖。',
    '-5度。',
    '角度是-5度。',
    '向左转-5度。',
    '经度-5度。',
    '坡度-5度。',
    '温差是-3.5度。',
    '温差-5℃。',
    '气温差-5度。',
    '温度变化-5度。',
    '温度偏差-5℃。',
    '气温+5度。',
    '气温5度。',
    '气温−0度。',
    '气温-0.00℃。',
    '气温-05度。',
    '气温-123度。',
    '气温-3.555度。',
    '气温-5度角。',
    '气温-5度至3度。',
    '气温-5度~0度。',
    '气温-5℃到-3℃。',
    '气温-5℃－3℃。',
    '气温-5℃/小时。',
    '气温-5℃+3℃。',
    '气温-5度=0度。',
    '气温-5℃左右至3℃。',
    '气温-5度编号A。',
    '气温1-5度。',
    '3-5℃。',
    '温度A-5℃。',
    '气温是--5度。',
    '*气温是-5度。*',
    '**气温**是-5度。',
    '气温是`-5度`。',
    '[气温是-5度。](x)',
    '- 5度。',
    '气温是- 5度。',
    '气温是-5°F。',
    '负五度。',
    '零下五度。',
    '一共是1,250.50元。',
    '电量剩下37%。',
    '验证码是0531。',
    '请乘坐G102次列车。',
    '请调到1.25倍速。',
    '3.14元。',
    '5*8>10。',
    'https://a.com，气温-5度。',
]


class Speech(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if {name:digest(GW/name) for name in PINS} != PINS:
            raise AssertionError('Edge28 source changed')
        cls.old = load(GW)
        with tempfile.TemporaryDirectory(dir=HERE) as stage:
            dest = Path(stage)/'gateway'
            dest.mkdir()
            for name in PINS:
                shutil.copyfile(GW/name, dest/name)
            subprocess.run(['patch','-F0','-p1','-i',str(HERE/'speech.patch')], cwd=stage, check=True)
            if sorted(f.name for f in dest.iterdir()) != sorted(PINS):
                raise AssertionError('unexpected patch output')
            cls.new = load(dest)

    def setUp(self):
        env = patch.dict(os.environ, CFG, clear=True)
        env.start()
        self.addCleanup(env.stop)
        os.environ[FLAG] = '1'

    def compare(self, parts, target=None):
        old, new = [replay(s, parts) for s in (self.old,self.new)]
        self.assertEqual(views(old), views(new), parts)
        if target is None:
            self.assertEqual([{k:v for k,v in row.items() if k!='step'} for row in old],
                             [{k:v for k,v in row.items() if k!='step'} for row in new], parts)
        else:
            self.assertEqual(compact(new,'spoken'),re.sub(r'[，。！？,!?;； ]','',target), parts)
            for r in new:
                # Check what each transport and retry actually receives, including
                # cases in which metadata and the literal UI str differ.
                if r['spoken'] != r['ui']:
                    for candidate in [r['http']] + r['normal'] + r['robust']:
                        core = lambda s: re.sub(r'[，。！？,!?;； ：:]','',s)
                        self.assertEqual(core(candidate), core(r['spoken']), (parts, r))
        return old,new

    def test_accepted(self):
        for text, target in GOOD.items():
            for parts in cuts(text):
                with self.subTest(parts=parts):
                    self.compare(parts, target)

    def test_declined(self):
        for text in BAD:
            for parts in cuts(text):
                with self.subTest(parts=parts):
                    self.compare(parts)

    def test_flags(self):
        for value in (None, '', 'true', '0', '01', ' 1', '1'):
            for protect in ('0','1'):
                if value == '1' and protect == '1':
                    continue
                os.environ['TTS_PROTECT_NUMBERS'] = protect
                if value is None:
                    os.environ.pop(FLAG,None)
                else:
                    os.environ[FLAG] = value
                for text in list(GOOD) + BAD:
                    parts = list(text)
                    self.assertEqual(replay(self.old,parts),replay(self.new,parts), (value,protect,text))

    def test_numeric_sign(self):
        for text in ['-5度，出门记得保暖。','温差是-3.5度。','角度是-5度。','气温是-5度至3度。']:
            for parts in cuts(text):
                old,new = self.compare(parts)
                for row in new:
                    if '-' in row['ui']:
                        for c in [row['http']] + row['normal'] + row['robust']:
                            self.assertIn('-',c, (parts, row))

    def test_terminal_options(self):
        for dedup in ('0','1'):
            for safe in ('0','1'):
                os.environ.update(TTS_PUNCT_DEDUP=dedup,TTS_TEXT_SAFE=safe)
                for text, expected in GOOD.items():
                    self.compare(list(text), expected)

    def test_numerals(self):
        src = ROOT/'tts/numerals.py'
        cases, = [ast.literal_eval(n.value) for n in ast.parse(src.read_bytes()).body
                  if isinstance(n,ast.Assign) and getattr(n.targets[0],'id','')=='CASES']
        self.assertEqual(len(cases),10)
        for name, text, reference in cases:
            self.compare(list(text),reference if name == 'date' else None)
            self.compare(list(reference))

    def test_bound(self):
        s = self.new._make_clause_splitter()
        s.feed('气温是-5度')
        self.assertTrue(s._speech_cut)
        for _ in range(8):
            s.feed(' ')
        self.assertFalse(s._speech_cut)
        for _ in range(600):
            s.feed('你好，')
            self.assertLessEqual(len(s._speech_left),40)
        s.finish()
        self.assertEqual(s.finish(),[])

    def test_clock_domain(self):
        # Independent reference over the 24 h clock, including leading zeroes.
        digits = '零一二三四五六七八九'
        def cardinal(n):
            if n < 10:
                return digits[n]
            tens, ones = divmod(n, 10)
            return (digits[tens] if tens > 1 else '') + '十' + (digits[ones] if ones else '')
        for h in range(24):
            for m in range(60):
                text = f'请在{h:02d}:{m:02d}出发。'
                when = cardinal(h) + '点'
                when += '整' if not m else ('零' if m < 10 else '') + cardinal(m) + '分'
                self.compare(list(text), '请在' + when + '出发。')

    def test_pending_cut(self):
        for text, first, next_step in [('请在9:35出发。',7,9), ('现在是9:35。',5,5),
                                      ('今天气温是-5度。',6,6), ('气温是-5度。',6,7),
                                      ('气温-12.5度。',8,9), ('-5度，出门记得保暖。',4,4),
                                      ('气温是-5度至2度。',6,7), ('请在9:35出发编号。',7,9)]:
            before, after = self.compare(list(text), GOOD.get(text))
            self.assertEqual((before[0]['step'],after[0]['step']), (first,next_step))
            print(text, 'first',first,'->',next_step,'robust', [row['robust'][0] for row in after])

    def test_metadata_does_not_leak(self):
        splitter = self.new._make_clause_splitter()
        text = '请在9:35出发。'
        chunks = [c for d in text for c in splitter.feed(d)] + splitter.finish()
        self.assertEqual(json.loads(json.dumps(chunks)), ['请在9:35','出发。'])
        self.assertIn('九点三十五分',self.new._tts_clause_text(chunks[0]))
        os.environ.pop(FLAG)
        self.assertEqual(self.new._tts_clause_text(chunks[0]),self.old._tts_clause_text(chunks[0]))

    def test_history(self):
        inputs = json.loads((HERE/'inputs.json').read_text())
        for name, sha in inputs.items():
            self.assertEqual(digest(ROOT/name), sha, name)
        paths = [ROOT/name for name in inputs if name.startswith('runs/')]
        count = collections.Counter(files=len(paths))
        for path in paths:
            for no,line in enumerate(path.read_text().splitlines(),1):
                count['rows'] += 1
                epochs = collections.defaultdict(list)
                for _,e in json.loads(line)['events']:
                    if e['type']=='llm_delta':
                        epochs[e.get('epoch')].append(e['delta'])
                if not epochs:
                    count['no_delta'] += 1
                for parts in epochs.values():
                    count['streams'] += 1
                    count['deltas'] += len(parts)
                    for kind, ds in (('recorded',parts), ('characters',list(''.join(parts)))):
                        before = replay(self.old, ds)
                        count[kind+'_clauses'] += len(before)
                        for val in ('0','1'):
                            os.environ[FLAG] = val
                            self.assertEqual(before, replay(self.new,ds), (path,no,kind,val))
        print('Historical replay:',dict(count))
        self.assertEqual(dict(count), dict(files=46,rows=584,no_delta=12,streams=623,deltas=16015,
                                           recorded_clauses=2578,characters_clauses=2561))


if __name__ == '__main__':
    print('patch SHA256',digest(HERE/'speech.patch'))
    print('positive',len(GOOD),'partitions',sum(len(t)+1 for t in GOOD))
    print('negative',len(BAD),'partitions',sum(len(t)+1 for t in BAD))
    unittest.main(verbosity=2)
