"""Offline numerals.py readback audit. Standard library, no model or device access.

From nx-eval: python3 -B tts/number_audit/audit.py runs/numbersT23 --rb runs/rbNums --out tts/number_audit/numbersT23
The output directory must be new. The input is always the same 10 x 2 plan.
"""
import argparse
import ast
import collections
import hashlib
import html
import json
from pathlib import Path
import re

PROBE = Path(__file__).resolve().parents[1] / 'numerals.py'
PROBE_SHA = 'a6a53b8b295172c17676574be912dfdc58c0802eee44e6d0f8099fc071f9834e'
ARMS = ('literal', 'spoken')
STATUS = ('一致', '不符', '歧义', '无法判断')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load_plan():
    source = PROBE.read_bytes()
    if sha(source) != PROBE_SHA:
        raise ValueError('numerals.py changed, recheck grammar and plan')
    # Do not import the probe or open sockets.
    cases, = [ast.literal_eval(node.value) for node in ast.parse(source).body
              if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', None) == 'CASES']
    return {name: (raw, spoken) for name, raw, spoken in cases}


CASES = load_plan()
PLAN = {name + '_' + arm: (inputs[i], inputs[1])
        for name, inputs in CASES.items() for i, arm in enumerate(ARMS)}
# Keep contexts anchored. Each slot includes its own units or classifier.
CONTEXT = {
    'temp': ('', '出门记得保暖'), 'delta': ('温差是', ''),
    'cost': ('', ''), 'money': ('一共是', ''), 'speed': ('请调到', ''),
    'date': ('请在', '出发'), 'pct': ('电量剩下', ''), 'code': ('验证码是', ''),
    'train': ('请乘坐', '次列车'), 'ratio': ('今天的比分是', '')}
# Width folding only. NFKC would wrongly turn e.g. superscript ² into 2.
WIDTH = {i: i - 0xfee0 for i in range(0xff01, 0xff5f)}
WIDTH.update(str.maketrans('−﹣﹪', '--%'))
DIGITS = '零一二三四五六七八九'
TRANS = str.maketrans(DIGITS + '〇幺两', '0123456789012')
NUM = r'[0-9零〇一二两三四五六七八九幺十百千]+'
SEQ = r'[0-9零〇一二三四五六七八九幺]+'


def cardinal(n):
    if n < 10:
        return DIGITS[n]
    scale, unit = next((s, u) for s, u in ((1000, '千'), (100, '百'), (10, '十')) if s <= n)
    high, low = divmod(n, scale)
    prefix = ('' if 10 <= n < 20 else DIGITS[high]) + unit
    if not low:
        return prefix
    return prefix + ('零' if low < scale // 10 else '') + ('一' if 10 <= low < 20 else '') + cardinal(low)


CARDINALS = {cardinal(n): str(n) for n in range(10000)}


def integer(text):
    if re.fullmatch(SEQ, text):
        return text.translate(TRANS)
    return CARDINALS.get(text.replace('两', '二').replace('〇', '零'))


def compact(text):
    # Keep spaces between ASCII numbers. "3 14" cannot silently become 314.
    text = text.translate(WIDTH).strip().rstrip('。!?,').strip()
    text = re.sub(r'(?<=[0-9])\s+(?=[0-9])', ' ', text)
    return re.sub(r'(?<![0-9])\s+|\s+(?![0-9])', '', text)


def slot(name, text):
    prefix, suffix = CONTEXT[name]
    text = compact(text)
    if not (text.startswith(prefix) and text.endswith(suffix)):
        return None
    value = text[len(prefix):len(text)-len(suffix)]
    if prefix:
        value = value.lstrip(',')
    if suffix:
        value = value.rstrip(',')
    return value


def assess(name, heard):
    """Compare one whole contextualized numeric slot. No substring pass or CER."""
    target = slot(name, CASES[name][1])
    value = slot(name, heard)
    observed = {'slot': value, 'target': target}

    def result(status, reason, **fields):
        reading = '待核听'
        if status == '一致':
            reading = ('参考写法' if value == target else
                       '数字转写' if re.search('[0-9]', value) else '其他写法')
        return dict(semantic=status, reading=reading, reason=reason, observed={**observed, **fields})

    def check(actual, expected, reason, **fields):
        match = actual == expected
        return result('一致' if match else '不符', '字段一致' if match else reason,
                      actual=actual, expected=expected, **fields)

    if not heard.strip():
        return result('无法判断', '空回读')
    if re.search(r'不对|改成|更正|或者|不是|应该是|还是', compact(heard)):
        return result('歧义', '含否定、纠正或备选项')
    if not value:
        return result('无法判断', '缺数字或上下文不匹配')
    if len(value) > 64:
        return result('无法判断', '字段过长')
    if value.endswith('.') and not value.endswith('..'):
        value = value[:-1]  # ASR sentence punctuation, never strip an internal decimal.
    if name in ('train', 'code'):
        token = re.fullmatch(r'([A-Za-z]*)(' + NUM + ')', value)
        if token:
            prefix, seq = token.groups()
            digits = integer(seq)
            expected = 'G102' if name == 'train' else '0531'
            if digits is None:
                return result('歧义', '编号中的数词无法唯一拆分')
            if re.search('[十百千]', seq) and prefix.upper() + digits == expected:
                return result('歧义', '数量读法不能确认逐位编号', prefix=prefix, digits=digits)
            return check(prefix.upper() + digits, expected, '前缀、位数、前导零或数字顺序不符',
                         prefix=prefix, digits=digits)
    if name in ('ratio', 'date'):
        pair = re.fullmatch(f'({NUM})(比|比上|点钟|点|时|:|\\.)({NUM})(分?)', value)
        if pair:
            left, sep, right, minute = pair.groups()
            first, second = integer(left), integer(right)
            observed.update(left=first, separator=sep, right=second, minute=minute)
            if first is None or second is None:
                return result('歧义', '非常规数词')
            if name == 'ratio':
                if minute or sep not in ('比', '比上', ':'):
                    return result('不符', '比分关系缺失或变为时间、小数')
                return check([first, second], ['2', '1'], '比分数字或顺序不符')
            if sep not in ('点', '点钟', '时', ':'):
                return result('不符', '时间分隔符变为比分或小数')
            if re.fullmatch(r'[零〇一二三四五六七八九幺]{2,}', right) or sep == '点' and len(second) == 1 and not minute:
                return result('歧义', '时间、逐位或小数读法待核听')
            return check(['9' if first == '09' else first, second], ['9', '35'], '时分不符')
        if re.fullmatch(NUM, value):
            return result('不符', '缺时间或比分关系')
    if name == 'pct':
        percent = re.fullmatch(f'(百分之|千分之)?({NUM})(%|‰|个百分点)?', value)
        if percent:
            pre, digits, post = percent.groups()
            number = integer(digits)
            observed.update(percent_prefix=pre, percent_suffix=post, digits=number)
            if pre and post:
                return result('歧义', '百分号重复')
            if pre == '千分之' or post in ('‰', '个百分点') or not (pre or post):
                return result('不符', '百分比标记缺失或单位变化')
            if number is None or re.fullmatch(r'[零〇一二三四五六七八九幺]{2,}', digits):
                return result('歧义', '百分比数词非常规')
            return check(number, '37', '电量百分比不符')
    quantity = {'temp': ('-5', '度'), 'delta': ('-3.5', '度'), 'speed': ('1.25', '倍速'),
                'cost': ('3.14', '元'), 'money': ('1250.5', '元')}
    if name in quantity:
        expected, unit = quantity[name]
        if unit == '元':
            price = re.fullmatch(f'({NUM})(?:元|块)([0-9一二两三四五六七八九零])(?:角|毛)(?:([0-9一二三四五六七八九零])分)?', value)
            if price and integer(price[1]) is not None:
                if re.fullmatch('[零〇一二三四五六七八九幺]{2,}', price[1]):
                    return result('歧义', '金额整数部分采用逐位写法')
                amount = integer(price[1]) + '.' + (price[2] + (price[3] or '')).translate(TRANS)
                return check(amount.rstrip('0').rstrip('.'), expected, '元角分金额不符', unit='元角分')
        parsed = re.fullmatch(r'(零下|负|正|[-+])?([0-9]{1,3}(?:,[0-9]{3})+|' + NUM +
                              r')(?:(点|\.)(' + NUM + r'))?(摄氏度|度|℃|°C|华氏度|℉|°F|倍速|倍|元|块钱|块|分|角|秒|%|米|公里|次)?', value)
        if parsed:
            sign, whole, dot, fraction, suffix = parsed.groups()
            suffix = {'摄氏度': '度', '℃': '度', '°C': '度', '块钱': '元', '块': '元', '倍': '倍速'}.get(suffix, suffix)
            whole_digits = integer(whole.replace(',', ''))
            observed.update(sign=sign, whole=whole_digits, separator=dot, fraction=fraction, unit=suffix)
            if suffix != unit:
                return result('不符', '单位缺失或错误')
            if (whole_digits is None or re.fullmatch('[零〇一二三四五六七八九幺]{2,}', whole)
                    or fraction and not re.fullmatch(SEQ, fraction)):
                return result('歧义', '数量或小数位写法非常规')
            actual = ('-' if sign in ('负', '零下', '-') else '') + whole_digits
            if fraction:
                actual += '.' + fraction.translate(TRANS).rstrip('0')
                actual = actual.rstrip('.')
            if name == 'money' and actual == expected:
                observed['fraction_digits'] = len(fraction)
                if len(fraction) != 2:
                    return result('一致', '金额相同，小数位数变化，尾零待核听', actual=actual, expected=expected)
            return check(actual, expected, '符号、整数或小数位不符')
    if len(re.findall(NUM, value)) > 1 or re.search(r'[0-9][, ]+[0-9]|[-+负零下]{2}', value):
        return result('歧义', '多组数字、分隔不明或重复')
    return result('无法判断', '未识别的上下文、数字或单位')


def group_records(records, readback=False):
    buckets = collections.defaultdict(list)
    for record in records:
        key = record.get('group' if readback else 'key')
        if key not in PLAN or record.get('round') != 0:
            raise ValueError(f'unexpected case/round: {key} {record.get("round")}')
        buckets[key].append(record)
    return buckets


def verify_chunks(record, samples):
    chunks = record.get('chunks')
    if not isinstance(chunks, list) or not chunks:
        return ['缺回读分块']
    pos, texts = 0, []
    for chunk in chunks:
        end = chunk.get('end_sample')
        if chunk.get('start_sample') != pos or not isinstance(end, int) or end <= pos or end > samples:
            return ['回读分块范围错误']
        if chunk.get('stopped_reason') != 'eos':
            return ['回读分块非 eos']
        text = chunk.get('text')
        if not isinstance(text, str):
            return ['回读分块缺文字']
        texts.append(text)
        pos = end
    if pos != samples or ''.join(texts) != record.get('heard'):
        return ['分块覆盖不足或拼接不一致']
    return []


def inspect_case(run, key, rows, readings, issues):
    name, arm = key.split('_')
    text, reference = PLAN[key]
    evidence = [dict(line=r['_line'], heard=r.get('heard'), ref=r.get('ref'),
                     status=r.get('status'), excluded=r.get('excluded'), pcm_sha256=r.get('pcm_sha256'))
                for r in readings]
    errors = []
    if len(rows) != 1:
        errors.append(f'合成记录 {len(rows)} 条')
    if len(readings) != 1:
        errors.append(f'回读记录 {len(readings)} 条')
    path = run / 'pcm' / (key + '_0.pcm')
    data = path.read_bytes() if path.is_file() else b''
    samples = len(data) // 2
    digest = sha(data) if data else None
    if not samples or len(data) % 2:
        errors.append('PCM 缺失或长度错误')
    elif not any(data):
        errors.append('PCM 全零')
    if len(rows) == 1:
        row = rows[0]
        if row.get('sha256') != digest or row.get('samples') != samples:
            errors.append('合成哈希或样本数不符')
        if not isinstance(row.get('active_ms'), (int, float)) or not row['active_ms'] > 0:
            errors.append('无有效语音时长')
    heard = readings[0].get('heard') if len(readings) == 1 else None
    for record in readings:
        if record.get('ref') != text or record.get('tag') != key + '_0':
            errors.append('回读文本或标签不符')
        if record.get('pcm_sha256') != digest or record.get('expected_sha256') != digest or record.get('expected_bytes') != len(data):
            errors.append('回读哈希或长度不符')
        if record.get('status') != 'ok' or record.get('excluded') != []:
            errors.append('回读失败、排除或缺状态')
        if not isinstance(record.get('heard'), str):
            errors.append('回读文字缺失')
        errors.extend(verify_chunks(record, samples))
    verdict = (dict(semantic='无法判断', reading='待核听', reason='、'.join(dict.fromkeys(errors)), observed={})
               if errors else assess(name, heard))
    return dict(key=key, case=name, arm=arm, text=text, reference=reference, heard=heard,
                evidence=evidence, pcm_sha256=digest, samples=samples, errors=errors,
                probe_issues=[issue for issue in issues if issue[0] == key], **verdict)


def audit(run, rb):
    if rb.is_dir():
        rb = rb / 'readback.jsonl'
    results_blob = (run / 'results.json').read_bytes()
    refs_blob = (run / 'references.json').read_bytes()
    readback_blob = rb.read_bytes()
    results = json.loads(results_blob)
    if (results.get('texts') != {k: pair[0] for k, pair in PLAN.items()}
            or list(results['texts']) != list(PLAN) or results.get('rounds') != 1
            or json.loads(refs_blob) != {k: pair[1] for k, pair in PLAN.items()}):
        raise ValueError('input does not match fixed numerals.py plan and references')
    rows = group_records(results['rows'])
    records = []
    for line_no, line in enumerate(readback_blob.splitlines(), 1):
        if not line.strip():
            continue
        record = json.loads(line)
        if record.get('kind') == 'tts' and Path(record.get('run', '')).name == run.name:
            records.append(dict(record, _line=line_no))
    readings = group_records(records, readback=True)
    rows = {k: inspect_case(run, k, rows[k], readings[k], results['issues']) for k in PLAN}
    pairs = []
    for name in CASES:
        left, right = (rows[name + '_' + arm]['semantic'] for arm in ARMS)
        pairs.append(dict(case=name, literal=left, spoken=right, transition=left + ' → ' + right))
    summaries = {}
    for arm in ARMS:
        subset = [row for row in rows.values() if row['arm'] == arm]
        summaries[arm] = dict(total=len(subset), semantic={s: sum(r['semantic'] == s for r in subset) for s in STATUS},
                              reading=dict(collections.Counter(r['reading'] for r in subset)),
                              invalid_inputs=sum(bool(r['errors']) for r in subset))
    return dict(run=str(run), rb=str(rb), matching_readbacks=len(records),
                sha256=dict(probe=PROBE_SHA, audit=sha(Path(__file__).read_bytes()), results=sha(results_blob),
                            references=sha(refs_blob), readback=sha(readback_blob)),
                arms=summaries, transitions=dict(collections.Counter(p['transition'] for p in pairs)),
                pairs=pairs, rows=list(rows.values()))


def render(report):
    def cell(text):
        return html.escape(str(text)).replace('|', '&#124;').replace('\n', '<br>').replace('\r', '&#13;')

    lines = ['# 普通话数字专项回读核对', '',
             f"合成 `{cell(report['run'])}`，回读 `{cell(report['rb'])}`，匹配 {report['matching_readbacks']} 条。",
             '', '固定十组，每组各一次。缺失、重复、静音或校验失败均保留在分母，计入无法判断。',
             '只核对带上下文的数字字段。保留符号、单位、时分、比分次序、编号前导零和字母，金额按数值比较。',
             '“参考写法”仅表示回读字段与参考用字相同。“数字转写”可能来自 ASR 自动归一化。',
             '“其他写法”表示数值对应但表述不同，例如金额少读或少写尾零。各项均需结合原音核听，不能推断实际读音或音质。',
             '', '| 输入 | 总数 | 一致 | 不符 | 歧义 | 无法判断 | 其中校验失败 | 参考写法 | 数字转写 | 其他写法 |',
             '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for arm, stats in report['arms'].items():
        counts = [stats['total'], *stats['semantic'].values(), stats['invalid_inputs'],
                  *(stats['reading'].get(s, 0) for s in ('参考写法', '数字转写', '其他写法'))]
        lines.append('| ' + arm + ' | ' + ' | '.join(map(str, counts)) + ' |')
    lines.extend(['', '## 固定对照', '', '| 项目 | 字面输入 → 规范输入 | 参考全文 |', '|---|---|---|'])
    for pair in report['pairs']:
        lines.append(f"| {pair['case']} | {pair['transition']} | {cell(CASES[pair['case']][1])} |")
    lines.extend(['', '## 原始回读', '', '| 项目 | 输入 | 行号与回读原文 | 字段 | 写法 | 判据 | 探针提示 |',
                  '|---|---|---|---|---|---|---|'])
    for row in report['rows']:
        heard = '<br>'.join(f"{r['line']} · {cell(json.dumps(r['heard'], ensure_ascii=False))}" for r in row['evidence'])
        issues = '、'.join(str(item[1]) for item in row['probe_issues'])
        lines.append('| ' + ' | '.join([row['key'], cell(row['text']), heard or '缺记录', row['semantic'],
                                         row['reading'], cell(row['reason']), cell(issues)]) + ' |')
    lines.extend(['', '逐条哈希、语义字段、原文和校验结果见同目录 report.json。', ''])
    return '\n'.join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path, help='numerals.py 合成目录')
    parser.add_argument('--rb', type=Path, required=True, help='回读目录或 JSONL')
    parser.add_argument('--out', type=Path, required=True, help='新的报告目录')
    args = parser.parse_args(argv)
    report = audit(args.run, args.rb)
    text = render(report)
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    (args.out / 'report.md').write_text(text, encoding='utf-8')
    print(json.dumps(report['arms'], ensure_ascii=False))


if __name__ == '__main__':
    main()
