"""Pure synthetic tests. No model, device or saved run data is required."""
import io
import json
import math
from pathlib import Path
import struct
import tempfile
import unittest
from contextlib import redirect_stdout

import audit


class NumericRoles(unittest.TestCase):
    def check(self, expected, examples):
        for case, values in examples.items():
            prefix, suffix = audit.CONTEXT[case]
            for value in values:
                with self.subTest(case=case, value=value):
                    row = audit.assess(case, prefix + value + suffix + '。')
                    self.assertEqual(row['semantic'], expected, row)
                    if expected != '一致':
                        self.assertEqual(row['reading'], '待核听')

    def test_all_20(self):
        self.assertEqual(len(audit.PLAN), 20)
        for key, (text, spoken) in audit.PLAN.items():
            with self.subTest(key=key):
                case, arm = key.split('_')
                result = audit.assess(case, text)
                self.assertEqual(result['semantic'], '一致')
                self.assertEqual(result['reading'], '数字转写' if arm == 'literal' else '参考写法')
                self.assertEqual(audit.assess(case, spoken)['reading'], '参考写法')

    def test_equivalent_fields(self):
        self.check('一致', {
            'temp': ['负5摄氏度', '－５度', '−5 度', '零下五度，'],
            'cost': ['３．１４元', '三块一毛四分', '三元一角四分', '三点一四零元'],
            'speed': ['1.25倍', '一点二五倍速'], 'date': ['九时三十五分', '09：35', '9点35分'],
            'delta': ['零下三点五度', '负3.50度'], 'pct': ['百分之37', '37％', '三十七%'],
            'code': ['０５３１', '〇五三幺'], 'train': ['g 102', 'Ｇ幺〇二'],
            'money': ['一千两百五十元五角', '1，250.5块钱', '一千二百五十点五元'],
            'ratio': ['2比1', '二比上幺', '２：１']})
        self.assertEqual(audit.assess('money', '一共是一千二百五十点五元')['reading'], '其他写法')
        self.assertEqual(audit.assess('money', '一共是1250.50元')['observed']['fraction'], '50')

    def test_unit_notation_and_precision(self):
        self.check('一致', {'temp': ['-5℃', '-5°C'], 'delta': ['−3.5℃']})
        self.check('不符', {'temp': ['-5℉', '-5华氏度', '-5°F'], 'pct': ['37‰', '千分之三十七']})
        self.check('歧义', {'money': ['一二五零元五角']})
        for frac in ('5', '50', '500', '五', '五零'):
            row = audit.assess('money', '一共是1250点' + frac + '元，')
            self.assertEqual(row['semantic'], '一致')
            self.assertEqual(row['observed']['fraction_digits'], len(frac))
            self.assertEqual('尾零' in row['reason'], len(frac) != 2)

    def test_recognized_errors(self):
        self.check('不符', {
            'temp': ['5度', '+5度', '正五度', '-5', '-6度', '-5元'],
            'cost': ['314元', '-3.14元', '3.41元', '3.14', '3.14角', '三元一角五分'],
            'speed': ['125倍速', '一点五二倍速', '1.25秒'],
            'date': ['九比三十五', '9.35', '935', '九点三十六分', '09:53'],
            'delta': ['三点五度', '-35度', '3.5度', '正3.5度', '负五点三度'],
            'pct': ['37', '三十七', '百分之七十三', '37个百分点', '73%'],
            'code': ['531', '五百三十一', '053', '05310', '0513', 'G0531'],
            'train': ['D102', '102', 'G012', 'G一二零', 'G0120', 'G1022'],
            'money': ['125050元', '1,250.05元', '一千二百五十点零五元', '1250.50'],
            'ratio': ['二点一', '2.1', '1:2', '一比二', '21', '二十一', '2:1分']})

    def test_ambiguous(self):
        self.check('歧义', {'date': ['九点三五', '九点五'], 'pct': ['百分之37%', '百分之三七'],
                           'money': ['12,50.50元'], 'train': ['G一百零二'],
                           'cost': ['3,14元', '三点十四元', '3.14元，3.14元', '三点一四元或者四元'],
                           'code': ['0531不对是0532', '0531，0531', '05 31'],
                           'ratio': ['2:1还是1:2', '2比1，2比1']})

    def test_unsupported(self):
        for case in audit.CASES:
            for text in ['', ' ', '不知道', '图片', '……', 'No audio', '测试文本']:
                self.assertEqual(audit.assess(case, text)['semantic'], '无法判断')
        for case, text in [('ratio', '2:1'), ('code', '验证码是⓪５３１'), ('cost', '³.14元'),
                           ('date', '请在9:35出发，9:35'), ('temp', '零下五度')]:
            self.assertNotEqual(audit.assess(case, text)['semantic'], '一致')

    def test_every_literal_digit_mutation(self):
        # A changed digit must never pass any role. This includes trailing zeros.
        tested = 0
        for name, (raw, _) in audit.CASES.items():
            for i, ch in enumerate(raw):
                if ch not in '0123456789':
                    continue
                for replacement in '0123456789':
                    if replacement != ch:
                        text = raw[:i] + replacement + raw[i+1:]
                        self.assertNotEqual(audit.assess(name, text)['semantic'], '一致', text)
                        tested += 1
        self.assertEqual(tested, 261)


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.run, self.rb = self.root / 'numbersSynthetic', self.root / 'rb'
        (self.run / 'pcm').mkdir(parents=True)
        self.rb.mkdir()
        self.results = dict(texts={}, rounds=1, rows=[], issues=[])
        self.refs, self.records = {}, []
        for index, (key, (text, spoken)) in enumerate(audit.PLAN.items()):
            data = b''.join(struct.pack('<h', int(8000 * math.sin(i * (index+1) * .03))) for i in range(4800))
            digest = audit.sha(data)
            (self.run / 'pcm' / (key + '_0.pcm')).write_bytes(data)
            self.results['texts'][key] = text
            self.refs[key] = spoken
            self.results['rows'].append(dict(key=key, round=0, sha256=digest, samples=4800, active_ms=200))
            self.records.append(dict(kind='tts', run='/offline/' + self.run.name, group=key, tag=key+'_0', round=0,
                                     ref=text, heard=text, status='ok', excluded=[], expected_bytes=9600,
                                     pcm_sha256=digest, expected_sha256=digest,
                                     chunks=[dict(start_sample=0, end_sample=1600, stopped_reason='eos', text=text[:2]),
                                             dict(start_sample=1600, end_sample=4800, stopped_reason='eos', text=text[2:])]))

    def save(self):
        for path, value in [('results.json', self.results), ('references.json', self.refs)]:
            (self.run / path).write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
        (self.rb / 'readback.jsonl').write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in self.records), encoding='utf-8')

    def test_cli(self):
        self.records.append(dict(self.records[0], run='unrelated'))
        self.records.append(dict(self.records[0], kind='other'))
        self.save()
        out = self.root / 'reports'
        args = [str(self.run), '--rb', str(self.rb / 'readback.jsonl'), '--out', str(out)]
        with redirect_stdout(io.StringIO()):
            audit.main(args)
        report = json.loads((out / 'report.json').read_text(encoding='utf-8'))
        self.assertEqual(report['matching_readbacks'], 20)
        self.assertEqual(report['transitions'], {'一致 → 一致': 10})
        self.assertEqual(len(report['rows']), 20)
        self.assertEqual(len(report['pairs']), 10)
        for arm in audit.ARMS:
            self.assertEqual(report['arms'][arm]['semantic']['一致'], 10)
        md = (out / 'report.md').read_text(encoding='utf-8')
        for key, (text, reference) in audit.PLAN.items():
            for token in (key, text, reference):
                self.assertIn(token, md)
        with self.assertRaises(FileExistsError):
            audit.main(args)

    def test_invalid_evidence(self):
        rows = self.results['rows']
        records = self.records
        records[0]['expected_bytes'] += 2
        records[1]['expected_sha256'] = 'bogus'
        records[2]['pcm_sha256'] = 'bogus'
        records[3]['ref'] = '别的文本'
        records[4]['excluded'] = ['silence']
        records[5]['chunks'][1]['start_sample'] += 1
        records[6]['chunks'][0]['stopped_reason'] = 'max_tokens'
        records[7]['chunks'][1]['end_sample'] -= 1
        records[8]['chunks'][1]['text'] += '多字'
        records[9]['status'] = 'error'
        records[10]['tag'] = 'wrong_0'
        rows[11]['samples'] += 1
        rows[12]['active_ms'] = 0
        rows[13]['sha256'] = 'bogus'
        (self.run / 'pcm' / records[14]['tag']).with_suffix('.pcm').unlink()
        data = bytes(9600)
        (self.run / 'pcm' / records[15]['tag']).with_suffix('.pcm').write_bytes(data)
        records[15]['expected_sha256'] = records[15]['pcm_sha256'] = rows[15]['sha256'] = audit.sha(data)
        records.append(dict(records[16], heard='重复|<冲突>'))
        rows.append(rows[17])
        del rows[18], records[19]
        self.save()
        report = audit.audit(self.run, self.rb)
        self.assertEqual(report['transitions'], {'无法判断 → 无法判断': 10})
        self.assertEqual([len(row['evidence']) for row in report['rows']][-4:], [2, 1, 1, 0])
        self.assertEqual(report['rows'][16]['evidence'][1]['heard'], '重复|<冲突>')
        self.assertIn('重复&#124;&lt;冲突&gt;', audit.render(report))
        self.assertIn('PCM 全零', report['rows'][15]['errors'])
        self.assertTrue(all(row['errors'] for row in report['rows']))

    def test_mixed_transitions_and_raw(self):
        for i, value in [(0, ' ５度，出门记得保暖。 '), (2, '3,14元'), (3, ''), (13, '验证码是531。')]:
            record = self.records[i]
            record['heard'] = value
            record['chunks'][0]['text'] = value[:2]
            record['chunks'][1]['text'] = value[2:]
        self.results['issues'].append(['temp_literal', 'audio'])
        self.save()
        report = audit.audit(self.run, self.rb)
        self.assertEqual(report['transitions'], {'一致 → 一致': 7, '不符 → 一致': 1, '歧义 → 无法判断': 1, '一致 → 不符': 1})
        self.assertEqual(report['rows'][0]['heard'], ' ５度，出门记得保暖。 ')
        self.assertEqual(report['rows'][0]['probe_issues'], [['temp_literal', 'audio']])
        self.assertEqual(report['rows'][0]['evidence'][0]['line'], 1)
        self.assertEqual(report['arms']['literal']['total'], 10)

    def test_missing_all(self):
        self.records.clear()
        self.results['rows'].clear()
        self.save()
        report = audit.audit(self.run, self.rb)
        self.assertEqual(report['transitions'], {'无法判断 → 无法判断': 10})
        self.assertEqual(report['matching_readbacks'], 0)

    def test_modified_plan_rejected(self):
        for mapping in (self.refs, self.results['texts']):
            raw = mapping['cost_literal']
            mapping['cost_literal'] = '篡改'
            self.save()
            with self.assertRaises(ValueError):
                audit.audit(self.run, self.rb)
            mapping['cost_literal'] = raw
        self.records[0]['round'] = 1
        self.save()
        with self.assertRaises(ValueError):
            audit.audit(self.run, self.rb)


if __name__ == '__main__':
    unittest.main()
