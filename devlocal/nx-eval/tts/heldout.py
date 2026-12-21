"""Fixed Mandarin holdout. Run both locked arms once, in the same order.

python3 -B tts/heldout.py --plan
python3 -B tts/heldout.py --check
RUN_DIR=runs/holdA python3 -B tts/heldout.py
python3 -B tts/heldout.py --audit runs/holdA --rb runs/rbHold

Only the third command contacts a worker. Pin the plan and source digests
externally before evaluation. Once used for tuning the set is no longer blind.
The native report keeps the literal prompt as the readback identity. The audit
also scores a fixed spoken reference on exactly the same verified transcripts.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path

import tts_probe as probe

# Six fixed blocks interleave categories to distribute warmup and clock drift.
# A pair gives literal input followed by one prespecified spoken rendering.
GROUPS = (
    ('daily', '日常单句', (
        '窗台上的薄荷又长出了新叶子。',
        '你能帮我把晾干的毛巾收进来吗？',
        '刚出炉的面包闻起来特别香。',
        '我把备用钥匙放在鞋柜最上层了。',
        '周末想不想去海边捡贝壳？',
        '楼下的修鞋铺今天照常营业。',
    )),
    ('short', '短首句', (
        '慢点！',
        '哪儿呢？',
        '没问题。',
        '找到了！原来夹在旧相册里。',
        '怎么啦？外面有人敲门吗？',
        '别急。热汤再晾一会儿就能喝了。',
    )),
    ('story', '故事和长句', (
        '傍晚，守塔人照例擦亮了玻璃，等到浓雾渐渐散去，他才发现最后一艘渔船已经悄悄靠岸了。',
        '奶奶每年都会把桂花晒干，装进带盖的瓷罐，等到冬天包汤圆的时候，再取出一小勺拌进馅里。',
        '那只小刺猬在篱笆旁转了好几圈，终于从落叶底下钻了过去，背上还挂着半片金黄的枫叶。',
        '为了让坐在最后一排的同学也能看清楚，老师把那幅地图从黑板上取下来，沿着过道慢慢走了一遍。',
        '老裁缝打开木箱，里面整整齐齐地摆着一排彩色线轴。最底下压着的，竟是他小时候画的第一张图样。',
        '天还没亮，送报员就骑车穿过了空荡荡的街巷，只有早点摊上的炉火和远处零星的灯光陪着他。',
    )),
    ('pause', '停顿和多标点', (
        '靠窗那排，留给家长；靠门这排，留给孩子。',
        '柜子里有三样东西：一把尺子、一卷胶带，还有一枚纽扣。',
        '“谁把伞拿走了？”妹妹问。“是我！”哥哥从楼上探出头来。',
        '听，雨停了……屋檐下还有水滴落下来的声音。',
        '往左看——对，就是那栋爬满藤蔓的小楼。',
        '风这么大，还放风筝吗？算了吧，改天再来！',
    )),
    ('neg', '否定和纠正', (
        '别把湿衣服放进抽屉，先挂到阳台上。',
        '我要的是无糖豆浆，不是低糖豆浆。',
        '刚才把方向说反了，出电梯后应该向左拐。',
        '除了标着红点的那盒，其余的都不用冷藏。',
        '订的是周四晚上的票，记错了，是周五晚上。',
        '不是所有的蘑菇都能吃，拿不准的就别采。',
    )),
    ('num', '数字和单位', (
        ('报名截止日期是 2027 年 4 月 16 日。', '报名截止日期是二零二七年四月十六日。'),
        ('末班渡轮将在 18:42 离港。', '末班渡轮将在十八点四十二分离港。'),
        ('冷冻室的温度降到了 -18℃。', '冷冻室的温度降到了零下十八摄氏度。'),
        ('扣除优惠后，实付 86.50 元。', '扣除优惠后，实付八十六元五角。'),
        ('本月用水量比上月减少了 12.5%。', '本月用水量比上月减少了百分之十二点五。'),
        ('这根绳子长 3.75 米，还差 25 厘米。', '这根绳子长三点七五米，还差二十五厘米。'),
    )),
    ('entity', '地名和专名', (
        '重庆的嘉陵江大桥上亮起了路灯。',
        '单老师正在给大家介绍山东的单县。',
        '我在长沙的橘子洲拍了一张合影。',
        '乐清的朋友给我寄来了一盒茶叶。',
        '请把《骆驼祥子》和《茶馆》放在同一层。',
        ('请到虹桥站 12 号检票口等候。', '请到虹桥站十二号检票口等候。'),
    )),
    ('mix', '中英混读', (
        ('请把 PDF 附件发给 Lucy。', '请把 P D F 附件发给 Lucy。'),
        '屏幕上出现了 Ready，接下来该按哪个键？',
        ('用 HDMI 线连接投影仪，再切换到输入源 2。', '用 H D M I 线连接投影仪，再切换到输入源二。'),
        ('先按 Ctrl 加 S 保存，再关闭窗口。', '先按 Control 加 S 保存，再关闭窗口。'),
        ('请给 A 区 07 号展台送一杯拿铁。', '请给 A 区零七号展台送一杯拿铁。'),
        '主持人说：“Welcome back！”观众又鼓起了掌。',
    )),
)
PIN = '4a5d54c180fe8b0a453dfd8c361fa2431071e0a8e0c783b6455bc69d0b1c11aa'


def encode(data):
    return (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+'\n').encode('utf8')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def plan():
    items = []
    for i in range(6):
        for code, label, values in GROUPS:
            value = values[i]
            text, spoken = (value, value) if isinstance(value, str) else value
            items.append(dict(key=f'h_{code}{i+1:02d}', category=label, text=text, spoken=spoken))
    return dict(version='zh-holdout-v1', count=48, rounds=1, retries=0,
                order='as_listed', worker_input='text', sample_rate=probe.SR,
                denominator='all_48_including_failed_and_missing',
                readback='paired_literal_and_spoken_never_minimum', items=items)


def frozen():
    value = plan()
    if sha(encode(value)) != PIN:
        raise ValueError('Plan digest mismatch. Do not change a registered holdout.')
    return value


def mapping(data, field):
    return {item['key']: item[field] for item in data['items']}


def save(root, report):
    tmp = root/'results.json.part'
    with tmp.open('xb') as f:
        f.write(encode(report))
    tmp.replace(root/'results.json')


def run(root, port, request=probe.request):
    data = frozen()
    texts = mapping(data, 'text')
    refs = mapping(data, 'spoken')
    meta = dict(plan_sha256=PIN, script_sha256=sha(Path(__file__).read_bytes()),
                probe_sha256=sha(Path(probe.__file__).read_bytes()), port=port)
    root.mkdir(exist_ok=True, parents=True)
    for name in ('results.json', 'results.json.part', 'heldout.json', 'plan.json', 'references.json', 'pcm'):
        if (root/name).exists() or (root/name).is_symlink():
            raise FileExistsError(root/name)
    (root/'pcm').mkdir()
    for name, value in [('plan.json', data), ('references.json', refs), ('heldout.json', meta)]:
        with (root/name).open('xb') as f:
            f.write(encode(value))
    result = dict(texts=texts, rounds=1, rows=[], issues=[], plan_sha256=PIN, attempts=[])
    save(root, result)
    print('Frozen before first request', json.dumps(meta), flush=True)
    for key, text in texts.items():
        attempt = dict(key=key, status='started')
        result['attempts'].append(attempt)
        save(root, result)
        try:
            packets, arrivals, total = request(port, text)
            row = probe.measure(packets, arrivals, total)
        except (ValueError, OSError, EOFError) as exc:
            result['issues'].append([key, repr(exc)])
            attempt.update(status='failed', error=repr(exc))
        else:
            with (root/'pcm'/f'{key}_0.pcm').open('xb') as f:
                f.write(b''.join(packets))
            result['rows'].append(dict(key=key, round=0, **row))
            attempt.update(status='captured', sha256=row['sha256'])
            if row['active_ms'] < 100 or (row['lead_ms'] or 0) >= 900 or row['clip_fraction'] > .001:
                result['issues'].append([key, 'audio'])
        save(root, result)
        print(len(result['attempts']), key, attempt['status'], flush=True)
    print('Captured', len(result['rows']), '/ 48. Issues', result['issues'])
    return 0 if len(result['rows']) == 48 else 2


def audit(root, rb):
    # Share all PCM and readback identity checks with the ordinary TTS report.
    import readback_report as report
    data = frozen()
    texts = mapping(data, 'text')
    refs = mapping(data, 'spoken')
    result = json.loads((root/'results.json').read_bytes())
    meta = json.loads((root/'heldout.json').read_bytes())
    if (sha((root/'plan.json').read_bytes()) != PIN or meta.get('plan_sha256') != PIN
            or result.get('plan_sha256') != PIN or result['rounds'] != 1
            or list(result['texts'].items()) != list(texts.items())
            or json.loads((root/'references.json').read_bytes()) != refs):
        raise ValueError('Holdout inputs, order, round count or references changed')
    attempts = result['attempts']
    if ([a['key'] for a in attempts] != list(texts)[:len(attempts)]
            or any(a['status'] not in ('captured','failed','started') for a in attempts)
            or any(a['status']=='started' for a in attempts[:-1])
            or [(a['key'], a['sha256']) for a in attempts if a['status']=='captured']
            != [(r['key'], r['sha256']) for r in result['rows']]):
        raise ValueError('Attempt ledger disagrees with the frozen order or recordings')
    notes = []
    if (meta['script_sha256'] != sha(Path(__file__).read_bytes())
            or meta['probe_sha256'] != sha(Path(probe.__file__).read_bytes())):
        notes.append('运行时脚本与当前版本哈希不同，请核对留档。')
    index = report.readbacks(rb, notes)
    rows, issues, _ = report.analyze(root, None, index, notes)
    categories = mapping(data, 'category')
    states = {a['key']: a['status'] for a in attempts}
    for row in rows:
        key = row['key']
        row.update(category=categories[key], attempt=states.get(key, 'unattempted'),
                   spoken=refs[key], literal_score=None, spoken_score=None)
        if row['cer'] is not None:
            row.update(literal_score=report.score(texts[key], row['heard']),
                       spoken_score=report.score(refs[key], row['heard']))

    def summary(group):
        paired = [r for r in group if r['literal_score'] is not None]
        out = dict(expected=len(group), captured=sum(r['valid'] for r in group),
                   paired=len(paired), unscored=len(group)-len(paired),
                   worker_complete=sum(r['complete'] is True for r in group),
                   worker_incomplete=sum(r['complete'] is False for r in group),
                   worker_unknown=sum(r['complete'] is None for r in group))
        for field in ('literal_score','spoken_score'):
            chars = sum(r[field]['ref_chars'] for r in paired)
            edits = sum(r[field]['edits'] for r in paired)
            out[field] = dict(ref_chars=chars, edits=edits, cer=edits/chars if chars else None)
        return out

    return dict(run=root.name, manifest=meta, attempts=len(attempts), overall=summary(rows),
                groups={label:summary([r for r in rows if r['category']==label]) for _,label,_ in GROUPS},
                method='仅在同一批音频与读回校验通过的样本上分别计算字面和预定读法的总编辑率，分母为各自参考字数。未评分项单列。英文拼读、同音字、数字转写需复听，读回不等于音质。',
                notes=notes, issues=issues, rows=rows)


def check():
    import contextlib
    import io
    import tempfile
    from collections import Counter
    import readback_report as report
    from readback import tts_items

    data = frozen()
    texts = mapping(data, 'text')
    if (len(texts) != 48 or len({report.norm(t) for t in texts.values()}) != 48
            or len({t[:24] for t in texts.values()}) != 48
            or Counter(mapping(data,'category').values()) != {name:6 for _,name,_ in GROUPS}):
        raise ValueError('Duplicate inputs or unbalanced categories')
    calls = []

    def fake(port, text):
        calls.append(text)
        if len(calls)==2:
            raise EOFError('simulated interrupted stream')
        return [((b'\0\0' if len(calls)==3 else b'\x00\x10') * 4800)], [10.], 20.

    with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
        root = Path(tmp)/'fake'
        with contextlib.redirect_stdout(io.StringIO()):
            code = run(root, 18404, fake)
        items = list(tts_items(root))
        if code != 2 or calls != list(texts.values()) or len(items) != 48 or not items[1]['excluded']:
            raise AssertionError('Failed rows or request order changed')
        sample = items[5]
        heard = data['items'][5]['spoken']
        sample.update(status='ok', pcm_sha256=sample['expected_sha256'], heard=heard,
                      chunks=[dict(text=heard, start_sample=0, end_sample=4800, stopped_reason='eos')])
        rb = root/'readback.jsonl'
        rb.write_bytes((json.dumps(sample, ensure_ascii=False)+'\n').encode())
        result = audit(root, [rb])
        sums = result['overall']
        if (sums['expected'] != 48 or sums['captured'] != 47 or sums['paired'] != 1
                or sums['literal_score']['cer'] <= 0 or sums['spoken_score']['cer'] != 0
                or result['rows'][2]['active_ms'] != 0):
            raise AssertionError('Failure, silence, dual-reference scoring or denominator lost')
        try:
            run(root, 18404, fake)
        except FileExistsError:
            pass
        else:
            raise AssertionError('Existing run was overwritten')
        (root/'plan.json').write_bytes(encode(dict(data, retries=1)))
        try:
            audit(root, [])
        except ValueError as exc:
            if 'Holdout inputs' not in str(exc): raise
        else:
            raise AssertionError('Changed plan was accepted')
    print('Offline OK. 48 fixed inputs, 8 groups, injected EOF and silence, paired CER, overwrite and tamper guards.')
    print('plan_sha256', PIN)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--plan', action='store_true')
    mode.add_argument('--check', action='store_true')
    mode.add_argument('--audit', type=Path, metavar='RUN')
    parser.add_argument('--rb', type=Path, action='append', default=[], help='readback directory or JSONL for audit')
    parser.add_argument('--out', type=Path, default=os.environ.get('RUN_DIR'))
    parser.add_argument('--port', type=int, default=18404)
    args = parser.parse_args()
    if args.rb and not args.audit:
        parser.error('--rb requires --audit')
    if args.plan:
        import sys
        sys.stdout.buffer.write(encode(frozen()))
        print('plan_sha256', PIN, file=sys.stderr)
        return 0
    if args.check:
        return check()
    if args.audit:
        output = audit(args.audit, args.rb)
        print(encode(output).decode('utf8'), end='')
        summary = output['overall']
        return 0 if summary['captured']==48 and (not args.rb or summary['paired']==48) else 2
    if not args.out or not 0 < args.port < 65536:
        parser.error('provide RUN_DIR or --out and a valid port')
    return run(args.out, args.port)


if __name__ == '__main__':
    raise SystemExit(main())
