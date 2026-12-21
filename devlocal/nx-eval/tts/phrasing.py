"""One pass, 24 direct requests, with no gateway, retries or synthesis stops.

RUN_DIR=runs/phraseA python3 -B tts/phrasing.py
python3 -B tts/phrasing.py --plan   # print the corpus, no socket or output files

results.json stores the literal worker inputs, exactly as in mandarin.py.
references.json maps each key to its intended readback text. For each group
compare the complete baseline, its variant and (where present) the ordered
split parts. A split uses two independent requests. Sum their synthesis time
and retain both failure statuses. Never compare just the successful half.
"""
import argparse
import json
import os
from pathlib import Path

from tts_probe import measure, request

# (key, baseline, variant key, variant, operation, optional split, optional spoken reference)
CASES = [
    ('retry', '苹果可以当零食。', 'retry_alt', '苹果可以当零食！', '末尾感叹号', (), None),
    ('story', '安静地享受时光。', 'story_alt', '安静地享受时光！', '末尾感叹号', (), None),
    ('polyphone', '银行门口停着一辆自行车。', 'polyphone_pause', '银行门口，停着一辆自行车。', '加逗号', (), None),
    ('fruit', '猕猴桃和柚子都含有维生素。', 'fruit_pause', '猕猴桃和柚子，都含有维生素。', '加逗号', (), None),
    ('rhetorical', '真的可以吗？我有点担心。', 'rhetorical_join', '真的可以吗，我有点担心。',
     '内部问号改逗号', ('真的可以吗？', '我有点担心。'), None),
    # devB actually sent the terminal full stop. Keep it identical in both arms.
    ('name_stop', '小明。记得你住在北京。', 'joined', '小明，记得你住在北京。', '内部句号改逗号', (), None),
    ('compute', '科学模拟等。它擅长并行处理大量数据。', 'compute_join', '科学模拟等，它擅长并行处理大量数据。',
     '内部句号改逗号', ('科学模拟等。', '它擅长并行处理大量数据。'), None),
    ('first', '首先。', 'first_alt', '首先！', '末尾感叹号', (), None),
    ('digits', '请在 9:35 乘坐 G102 次列车。', 'digits_spoken', '请在九点三十五分乘坐 G 一零二次列车。',
     '时间与车次展开', (), '请在九点三十五分乘坐G一零二次列车。'),
    ('english', '请打开 Wi-Fi，然后检查 USB 连接。', 'english_spaced', '请打开 Wi Fi，然后检查 U S B 连接。',
     '英文分词与逐字母拼读', (), '请打开WiFi，然后检查USB连接。'),
]


def corpus():
    texts, refs, groups = {}, {}, []
    for key, source, other, variant, change, parts, spoken in CASES:
        split = [f'{key}_part{i+1}' for i in range(len(parts))]
        if parts and ''.join(parts) != source:
            raise ValueError(f'split differs from source for {key}')
        for name, text, ref in [(key, source, spoken or source), (other, variant, spoken or source),
                                *((n, t, t) for n, t in zip(split, parts))]:
            if name in texts:
                raise ValueError(f'duplicate key {name}')
            texts[name], refs[name] = text, ref
        groups.append(dict(baseline=key, variant=other, change=change, split=split))
    if len(texts) != 24 or len(set(texts.values())) != 24:
        raise ValueError('expected 24 distinct requests')
    return texts, refs, groups


def dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n'


def run(root, port):
    texts, refs, groups = corpus()
    root.mkdir(parents=True, exist_ok=True)
    for name in ('pcm', 'results.json', 'references.json', 'phrasing.json', 'results.json.part'):
        if (root / name).exists():
            raise FileExistsError(root / name)
    (root / 'pcm').mkdir()
    (root / 'references.json').write_text(dump(refs), encoding='utf8')
    (root / 'phrasing.json').write_text(dump(dict(port=port, groups=groups)), encoding='utf8')
    report = dict(texts=texts, rounds=1, rows=[], issues=[])

    def save():
        tmp = root / 'results.json.part'
        tmp.write_text(dump(report), encoding='utf8')
        tmp.replace(root / 'results.json')

    save()
    for key, text in texts.items():
        try:
            packets, arrival, total = request(port, text)
            row = measure(packets, arrival, total)
        except (ValueError, OSError, EOFError) as exc:
            report['issues'].append([key, repr(exc)])
            print(key, repr(exc), flush=True)
        else:
            (root / 'pcm' / f'{key}_0.pcm').write_bytes(b''.join(packets))
            report['rows'].append(dict(key=key, round=0, **row))
            if row['active_ms'] < 100 or (row['lead_ms'] or 0) >= 900 or row['clip_fraction'] > .001:
                report['issues'].append([key, 'audio'])
            print(key, row['active_ms'], row['lead_ms'], row['total_ms'], flush=True)
        save()
    print(len(report['rows']), report['issues'])
    return 0 if len(report['rows']) == len(texts) else 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=os.environ.get('RUN_DIR'))
    parser.add_argument('--port', type=int, default=18404)
    parser.add_argument('--plan', action='store_true')
    args = parser.parse_args()
    if args.plan:
        texts, refs, groups = corpus()
        print(dump(dict(texts=texts, references=refs, groups=groups)), end='')
        return 0
    if not args.out or not 0 < args.port < 65536:
        parser.error('provide RUN_DIR or --out and a valid port')
    return run(args.out, args.port)


if __name__ == '__main__':
    raise SystemExit(main())
