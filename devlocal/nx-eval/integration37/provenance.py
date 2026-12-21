#!/usr/bin/env python3
"""Read local NX evidence only. Never import guard, run a probe or replace an output."""
import argparse
import csv
import hashlib
import json
import re
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = 'reports/evidence/a-backup10'
A_INDEX = 'reports/evidence/a-archive10.txt'
COMMON_B = 'warm14B-common'
POLICY = 'python/apxinf/policies/impls/qwen3_asr.py'
GATEWAY = 'gateway/session_orchestrator.py'
SERVER = 'workers/qwen3_tts_server.py'
CACHE = 'APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS'
ASSETS = ['ASR_MODEL_DIR', 'ASR_TOKENIZER_DIR', 'LLM_MODEL_DIR', 'TTS_MODEL_DIR', 'TTS_VOICEPACK']
INPUTS = {}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def read(name):
    data = (ROOT / name).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    require(INPUTS.setdefault(name, digest) == digest, f'input changed during audit: {name}')
    return data


def sha(name):
    read(name)
    return INPUTS[name]


def doc(name):
    return json.loads(read(name))


def link(name, label=None):
    return f'[{label or Path(name).name}]({(ROOT / name).as_uri()})'


def delta(old, new):
    return {k: [old.get(k), new.get(k)] for k in sorted(old.keys() | new.keys())
            if old.get(k) != new.get(k)}


def inspect_run(label, arm, part='all'):
    base = f'runs/{label}/'
    env = doc(base + 'env.json')
    run = Path(env.pop('RUN_DIR'))
    require(run.name == label and env.pop('LLM_PID_FILE') == str(run / 'llm.pid'), label)
    app = Path(env['QWEN3_ASR_PY_ROOT']).parent
    root = run.parents[1]
    require(app == root / 'apps' / env.get('APP_VARIANT', 'A' if arm == 'As' else arm), label)
    inv = doc(base + 'invocation.json') if (ROOT / base / 'invocation.json').exists() else None
    if inv:
        require((inv['arm'], inv['parts'], inv['app']) == (arm, part, str(app)), label)
    else:
        require(label in ('smokeA', 'ttsA', 'ttsB'), label + ' missing invocation')
    hashes = doc(base + 'sha.json')
    paths = {'LLM': env['LLM_BIN'], 'ASR': env['ASR_SO_DIR'] + '/apxinf_py.so',
             'TTS': env['TTS_LIB_DIR'] + '/apxinf_py.so'}
    binaries = {key: hashes[path] for key, path in paths.items()}
    require(all(re.fullmatch('[0-9a-f]{64}', h) for h in binaries.values()), label)
    files = {k[len(str(app))+1:]: h for k, h in hashes.items() if k.startswith(str(app) + '/')}
    require({GATEWAY, SERVER, 'workers/asr_worker.py'} <= files.keys(), label)
    for path, digest in files.items():
        require(sha(f'apps/{app.name}/{path}') == digest, f'{label} local app drift: {path}')
    source = {p: hashes.get(str(root / p)) for p in ['guard.py', 'B.env', 'voice.py', 'paced14/voice.py',
              'asr/worker_eval.py', 'llm/common.py', 'tts/tts_probe.py', 'tts/heldout.py', 'catalog.json']}
    if inv:
        require(source['B.env'] == sha('B.env'), label + ' base environment')
    if arm in ('Ah', 'As', 'Ac', 'F32'):
        override = arm + '.json'
        require(hashes[str(root / override)] == sha(override) and doc(override).items() <= env.items(), override)
    require(env[CACHE] == '1', label + ' prefill cache')
    log = read(label + '.log').decode(errors='replace')
    exit_codes = re.findall(r'\[EXIT\] exit_code=(\d+)', log)
    require(len(exit_codes) == 1, label + ' missing or ambiguous exit')
    commands = re.findall(r'^RUN (.+)$', log, re.M)
    if inv:
        require(commands == inv['commands'], label + ' command mismatch')
    expected = ['llm', 'tts', 'asr', 'gw'] if part == 'all' else [part]
    ready = re.findall(r'^(llm|tts|asr|gw) ready ', log, re.M)
    require(expected == ready and f"reaped {expected + ['probe']}" in log, label + ' lifecycle')
    memory = list(csv.DictReader(read(base + 'memory.tsv').decode().splitlines(), delimiter='\t'))
    low = min(memory, key=lambda x: int(x['avail_kib']))
    minimum = int(low['avail_kib']) / 1024
    swap = (int(memory[0]['swap_free_kib']) - min(int(x['swap_free_kib']) for x in memory)) / 1024
    peak = max(int(x['temp_mC']) for x in memory) / 1000
    require(f'min MiB {int(minimum)} reaped' in log, label + ' memory')
    stop = re.search(r"RuntimeError: \('safety stop', '([^']+)', (\d+), (\d+), (\d+)\)", log)
    if stop:
        require(stop.groups() == tuple(memory[-1][key] for key in ('phase', 'avail_kib', 'swap_free_kib', 'temp_mC')), label)
    if label in ('smokeA', 'fitAs'):
        require(stop and minimum < 2150 and exit_codes == ['1'], label)
    else:
        require(not stop and exit_codes == ['0'], label + ' incomplete')
    buckets = []
    if 'tts' in ready:
        buckets = re.findall(r'codec graph (\d+) frames captured', read(base + 'tts.log').decode())
        require(','.join(buckets) == env['APXINF_QWEN3TTS_CODEC_BUCKETS'], label + ' codec graphs')
    rows = []
    if (ROOT / base / 'voice.jsonl').is_file():
        rows = [json.loads(line) for line in read(base + 'voice.jsonl').splitlines()]
    fit = None
    if label.startswith('fit'):
        require(inv and inv['commands'][0].startswith('voice.py '), label)
        needed = inv['commands'][0].split()[1:]
        valid = all(len(r['asr']) == 1 and r['replies'] == 1 and not r['error'] and r.get('voice_ms')
                    and not r['multi_epoch'] for r in rows)
        fit = bool(not stop and minimum > 2400 and swap < 32 and peak < 84 and valid and needed
                   and [r['id'] for r in rows] == needed and len(set(needed)) == len(needed))
    return dict(arm=arm, app=app.name, parts=part, invocation=inv, commands=commands, env=env,
                binary_sha256=binaries, app_sha256=files, source_sha256=source, captured_buckets=buckets,
                exit=int(exit_codes[0]), stop=stop.group(1) if stop else None, minimum_MiB=minimum,
                extra_swap_MiB=swap, peak_C=peak, fit_checks=fit, voice_rows=len(rows),
                voice_inputs=[[r['id'], r['sha256'], r['eos']] for r in rows],
                errors=sum(bool(r['error']) for r in rows), compromised=sum(bool(r.get('compromised')) for r in rows))


def archive(a):
    index = {path: h for h, path in re.findall(r'^([a-f0-9]{64})  (.+)$', read(A_INDEX).decode(), re.M)}
    for path in ('scripts/start_qwen3_stack.sh', 'scripts/restart_tts.sh', GATEWAY, SERVER):
        name = 'apps/A/' + path
        require(sha(name) == index[path], path)
        if path.endswith('.sh'):
            require('${' + CACHE + ':-99}' in read(name).decode(), name)
        else:
            require(a['app_sha256'][path] == index[path], name)
    for key, path in [('LLM', 'llm-server/apxinf-llm-server'), ('ASR', 'asr06cb/apxinf_py.so'),
                      ('TTS', 'tts_nodev_shift/apxinf_py.so')]:
        require(a['binary_sha256'][key] == index[path], key)
    for line in read(ARCHIVE + '/hashes.sha256').decode().splitlines():
        digest, name = line.split()
        require(sha(ARCHIVE + '/' + name) == digest, name)
    text = read(ARCHIVE + '/gateway.log').decode().rsplit('GET /health ', 1)[1]
    values = [float(x) for x in re.findall(r'\[gw\] ttfa=([\d.]+)', text)]
    require('asr spec=True' in text and 'asr spec=True' in read('runs/smokeA/gw.log').decode(), 'spec ASR')
    return dict(recorded_sha256=index, after_last_health_ttfa_ms=values, median_ms=median(values))


def paired(runs, first, second, kind):
    def load(label, name):
        return doc(f'runs/{label}/{name}.json')
    l, r = runs[first], runs[second]
    name = {'asr': 'asr', 'llm': 'common', 'tts': 'results'}[kind]
    a, b = load(first, name), load(second, name)
    xs, ys = [v['items' if kind == 'asr' else 'rows'] for v in (a, b)]
    probe = {'asr': 'asr/worker_eval.py', 'llm': 'llm/common.py', 'tts': 'tts/tts_probe.py'}[kind]
    script = l['source_sha256'][probe]
    require(script == r['source_sha256'][probe] and (script or first == 'ttsA'), probe)
    if script:
        require(sha(probe) == script, probe + ' source drift')
    if kind == 'asr':
        fields, metric, output = ['id', 'round', 'ref', 'sha256'], 'wall_ms', 'text'
        require(a['manifest_sha256'] == b['manifest_sha256'] == sha('asr/manifest.jsonl'), first)
        require(delta(a['config'], b['config']).keys() <= {'out'} and a['config']['mode'] == 'pcm', first)
        require(a['complete'] and b['complete'] and all(x['ok'] for x in xs + ys), first)
    elif kind == 'llm':
        fields, metric, output = ['topic', 'turn', 'request_sha256'], 'ttft_ms', 'text'
        require(a['complete'] and b['complete'] and a['history'] == b['history'] == 'fixed', first)
        require(all(a[k] == b[k] for k in ('system', 'temperature', 'max_tokens')), first)
    else:
        fields, metric, output = ['key', 'round'], 'first_ms', 'sha256'
        require(a['texts'] == b['texts'] and a['rounds'] == b['rounds'], first)
        if first.startswith('hold'):
            protocol = load(first, 'heldout')
            require(protocol == load(second, 'heldout') and protocol['probe_sha256'] == script, first)
            require(protocol['script_sha256'] == sha('tts/heldout.py') == l['source_sha256']['tts/heldout.py']
                    == r['source_sha256']['tts/heldout.py'], first + ' heldout source')
            require(a['plan_sha256'] == b['plan_sha256'] == sha(f'runs/{first}/plan.json') == sha(f'runs/{second}/plan.json'), first)
        for label, rows in [(first, xs), (second, ys)]:
            for x in rows:
                pcm = f"runs/{label}/pcm/{x['key']}_{x['round']}.pcm"
                require(sha(pcm) == x['sha256'], pcm)
    keys = [[tuple(x[k] for k in fields) for x in rows] for rows in (xs, ys)]
    require(keys[0] == keys[1] and len(set(keys[0])) == len(xs) > 0, first + ' pairing')
    stats = dict(left=first, right=second, n=len(xs), same_output=sum(x[output] == y[output] for x, y in zip(xs, ys)),
                 metric=metric, medians=[median(x[metric] for x in rows) for rows in (xs, ys)],
                 paired_median_ms=median(y[metric]-x[metric] for x, y in zip(xs, ys)), probe_sha256=script)
    if kind == 'tts':
        stats.update(issues=[len(t['issues']) for t in (a, b)],
                     weighted_rtf=[sum(x['total_ms'] for x in rows)/sum(x['audio_ms'] for x in rows) for rows in (xs, ys)])
    if kind == 'asr':
        stats['cer'] = [sum(x['edits'] for x in rows)/sum(x['ref_chars'] for x in rows) for rows in (xs, ys)]
    return stats


def collect(f32):
    INPUTS.clear()
    for name in ('integration37/provenance.py', 'admission.py', 'guard.py', 'B.env', 'F32.json', 'start_stack.sh',
                 'voice.py', 'paced14/voice.py', 'runs/modelIDs/weights.json'):
        read(name)
    anchors = {'A': 'smokeA', 'B': 'fitB03', 'Ah': 'fitAh06'}
    if (ROOT / 'runs' / f32).is_dir():
        anchors['F32'] = f32
    batch = {'smokeA': 'A', 'fitAs': 'As', 'fitAc': 'Ac', 'fitB03': 'B', 'fitAh06': 'Ah'}
    if 'F32' in anchors:
        batch[f32] = 'F32'
    runs = {label: inspect_run(label, arm) for label, arm in batch.items()}
    for arm in ('A', 'B'):
        for prefix, part in [('asr', 'asr'), ('llm', 'llm'), ('hold08', 'tts'), ('tts', 'tts')]:
            runs[prefix+arm] = inspect_run(prefix+arm, arm, part)
    runs['memAh06'] = inspect_run('memAh06', 'Ah', 'asr')
    for left, right in [(COMMON_B, 'hybrid16-common'), ('warm18B-turns', 'hybrid16-turns')]:
        l = runs[left] = inspect_run(left, 'B')
        r = runs[right] = inspect_run(right, 'Ah')
        require(l['voice_inputs'] == r['voice_inputs'] and l['commands'] == r['commands'], left)
        for path in ['voice.py', 'paced14/voice.py']:
            require(l['source_sha256'][path] == r['source_sha256'][path] == sha(path), path)
    a, b, ah = [runs[anchors[k]] for k in ('A', 'B', 'Ah')]
    for label, run in runs.items():
        require(all(run['env'][key] == a['env'][key] for key in ASSETS), label + ' assets')
        if run['arm'] in anchors:
            ref = runs[anchors[run['arm']]]
            for key in ('env', 'binary_sha256'):
                require(ref[key] == run[key], label + ' ' + key)
            shared = ref['app_sha256'].keys() & run['app_sha256'].keys()
            require(all(ref['app_sha256'][k] == run['app_sha256'][k] for k in shared), label + ' app')
    for arm, label in anchors.items():
        if arm != 'A':
            require(runs[label]['source_sha256']['guard.py'] == sha('guard.py'), label + ' guard')
            require(runs[label]['fit_checks'], label + ' not eligible')
    require(delta(runs['asrA']['app_sha256'], ah['app_sha256']).keys() == {POLICY}, 'Ac code')
    require(delta(a['binary_sha256'], ah['binary_sha256']).keys() == {'ASR'} and
            ah['binary_sha256']['ASR'] == b['binary_sha256']['ASR'], 'hybrid identity')
    require(runs['fitAc']['binary_sha256'] == runs['fitAs']['binary_sha256'] == a['binary_sha256'], 'A variants')
    require(not runs['fitAc']['fit_checks'] and runs['fitAc']['minimum_MiB'] <= 2400, 'Ac reserve')
    if 'F32' in anchors:
        require(delta(b['binary_sha256'], runs[f32]['binary_sha256']).keys() == {'LLM'}, 'F32 identity')
        expected = 'w00_weather w03_fruits n02_short_command n03_math_question w01_greet w_30s'.split()
        rows = [json.loads(line) for line in read('runs/' + f32 + '/voice.jsonl').splitlines()]
        require([r['id'] for r in rows] == expected, f32 + ' expected six cases')
        require(runs[f32]['source_sha256']['catalog.json'] == sha('catalog.json'), f32 + ' catalog')
        catalog = {r['id']: r for r in doc('catalog.json')}
        for r in rows:
            require(r['sha256'] == catalog[r['id']]['sha256'] and r['eos'] is False, r['id'])
        runs[f32]['non_llm'] = {r['id']: r['metrics']['reply_source'] for r in rows
                               if r['metrics'].get('llm_generated') is False}
    pairs = [paired(runs, x, y, runs[x]['parts']) for x, y in [('asrA', 'asrB'), ('llmA', 'llmB'),
             ('hold08A', 'hold08B'), ('ttsA', 'ttsB'), ('asrA', 'memAh06'), ('asrB', 'memAh06')]]
    require([p['n'] for p in pairs] == [448, 24, 48, 10, 448, 448], 'direct denominators')
    differences = {f'{start}_to_{end}': delta(runs[anchors[start]]['env'], runs[anchors[end]]['env'])
                   for start, end in [('A', 'B'), ('A', 'Ah'), ('B', 'F32')] if end in anchors}
    return dict(anchors=anchors, archive=archive(a), runs=runs, env_differences=differences,
                direct=pairs, input_sha256=INPUTS.copy())


def report(data, out):
    runs, anchors, archive_data = data['runs'], data['anchors'], data['archive']
    names = list(anchors.values())
    lines = ['# Orin NX 基线溯源与可比范围', '',
             '**整机主对照用 B。** A 的受保护整机试跑已中止。Ah 只代表混合配置。'
             'A 与 B 的三个单模型可各自做同输入比较，三项时间相加无法还原整机体验。', '',
             '## A 的历史档案和隔离实验', '',
             f"- {link(A_INDEX)} 的三项二进制、会话编排和 TTS 服务哈希与实验 A 一致。"
             f"已重算本地 {link('apps/A/scripts/start_qwen3_stack.sh')} 和 {link('apps/A/scripts/restart_tts.sh')}，均匹配档案。"
             f"历史启动顺序为 TTS、ASR、LLM、网关，使用 8100 系列端口。两脚本的 `{CACHE}` 默认 99，允许外部覆盖。档案没有完整进程环境，不能断定当时实取 99。",
             f"- 已按 {link(ARCHIVE+'/hashes.sha256')} 复核四份历史日志。{link(ARCHIVE+'/gateway.log')} 最后一次健康检查后"
             f"共 {len(archive_data['after_last_health_ttfa_ms'])} 条网关 TTFA，中位数 {archive_data['median_ms']:.1f} ms。缺少配对输入哈希与客户端收包时间，仅供追溯。",
             f"- 隔离实验采用 18400 系列端口，按 LLM、TTS、ASR、网关依次就绪。{link('guard.py')} 从 {link('B.env')} 派生 A，移除部分策略、替换二进制和参数，强制缓存长度 1。"
             f"{link('start_stack.sh')} 也明确拒绝 99。{link('runs/smokeA/env.json','实验 A 环境')} 有额外显式开关，不能把档案默认值填入实跑记录。",
             f"- A 网关在 {link('apps/A/'+GATEWAY)} 中默认在 2 帧静音后尝试投机识别，生成温度为 0.7。档案和 {link('runs/smokeA/gw.log','实验 A 网关日志')} 均出现 `asr spec=True`。"
             '移除环境项不等于禁用投机识别。B 还显式开启投机整轮、文本端点与稳健流式合成，温度为 0。', '',
             '## 实跑身份', '', '表中为 SHA-256 前 12 位。批次链接指向各自的原始哈希清单。', '',
             '|版本|批次|应用|ASR 库|LLM 服务|TTS 库|网关编排|TTS 服务|', '|---|---|---|---|---|---|---|---|']
    for label in names:
        r = runs[label]
        ids = [r['binary_sha256'][k] for k in ('ASR', 'LLM', 'TTS')] + [r['app_sha256'][k] for k in (GATEWAY, SERVER)]
        lines.append(f"|{r['arm']}|{link('runs/'+label+'/sha.json',label)}|{r['app']}|" + '|'.join(f'`{x[:12]}`' for x in ids) + '|')
    lines += ['', '各批次指向相同的 Qwen3-ASR-0.6B、1.7B 分词器目录、MiniCPM5-2B-int8、Qwen3-TTS-12Hz-1.7B-int8 和 vp_17。'
              f"{link('runs/modelIDs/weights.json','权重清单')} 是单独采集的快照，不能证明每次都重新校验了权重字节。"
              '单模型运行也会登记全部三项二进制，实际启动项以调用记录和就绪、回收日志为准。', '',
              '|环境项|' + '|'.join(link('runs/'+n+'/env.json', runs[n]['arm']) for n in names) + '|', '|---|' + '---|'*len(names)]
    for key in [CACHE, 'APXINF_TTS_PREFILL_GRAPH_BUCKETS', 'APXINF_QWEN3TTS_CODEC_BUCKETS',
                'APXINF_QWEN3TTS_MAX_WINDOW', 'APXINF_LLM_WARM_BUCKETS', 'APXINF_MINICPM5_KV_CAPACITY',
                'APXINF_MINICPM5_PREFILL_CAPACITY', 'CUDA_MODULE_LOADING', 'ASR_NATIVE_TOKENIZER', 'ASR_RAW_PCM',
                'CLAUSE_FIRST_MIN_CHARS', 'CLAUSE_FIRST_MAX_CHARS', 'VAD_SPEC_TURN', 'VAD_TEXT_ENDPOINT',
                'GW_LLM_TEMPERATURE', 'APXINF_LLM_KV_PROMPT_ONLY', 'EDGE_TTS_PREBUFFER_MS']:
        lines.append(f'|`{key}`|' + '|'.join(runs[n]['env'].get(key, '—') for n in names) + '|')
    lines += ['', '“—”表示未在批次环境中显式记录。各整机批次的 codec 桶已与 TTS 捕获日志逐项核对。', '',
              f"**Ah** 按 {link('Ah.json')} 采用 Ac，保留 A 的 LLM、TTS 库、网关和 TTS 服务。将 ASR 库换为 B 的版本，"
              f"改用 {link('apps/Ac/'+POLICY,'原生分词实现')}。以 {link('runs/asrA/sha.json','A 的应用记录')} 对齐相对路径，Ac 仅此策略文件不同。"
              'Ah 同时设置 KV 1536、预填充容量 256、CUDA 延迟加载、最大及共享 codec 桶 42。不能将差异单独归给分词或 ASR 库。', '']
    if 'F32' in anchors:
        label = anchors['F32']
        sources = '、'.join(f'`{k}` 走 `{v}`' for k,v in runs[label]['non_llm'].items())
        lines += [f"**F32** 的 {link('F32.json')} 哈希和配置覆盖项与实跑一致。沿用 B 的 ASR 与 TTS 库，换用 UTF-8 KV 服务、Edge28 网关及工作进程，"
                  '开启原生分词、原始 PCM 和仅提示词 KV 复用，改用 28 帧桶及 150 ms 预缓冲。'
                  f"{link('runs/'+label+'/voice.jsonl','六条试跑')} 中明确标记非 LLM 生成的条目共 {len(runs[label]['non_llm'])} 条。{sources}。该试跑仅支持整机准入判断。", '']
    else:
        lines += [f"**F32** 只有 {link('F32.json','配置声明')}，缺少指定的本地整机试跑。没有据此推断实际加载的程序或配置。", '']
    lines += ['## 保护与准入', '',
              f"{link('guard.py')} 的硬保护包括可用内存低于 2150 MiB、新增交换超过 64 MiB 或温度超过 85 °C。"
              f"按 {link('admission.py')} 核对整机试跑时，另要求最低可用内存大于 2400 MiB、新增交换低于 32 MiB、温度低于 84 °C，并核对退出、回收和逐轮记录。"
              '下表来自采样，无法排除采样间的短时峰值。各试跑长度、输入不同。', '',
              '|版本|保护日志|最低可用 MiB|最大新增交换 MiB|峰温 °C|退出码|记录行|结论|', '|---|---|---:|---:|---:|---:|---:|---|']
    for name in ['smokeA','fitAs','fitAc'] + names[1:]:
        r = runs[name]
        verdict = f"内存保护于 `{r['stop']}`" if r['stop'] else ('试跑通过' if r['fit_checks'] else '余量不足')
        lines.append(f"|{r['arm']}|{link(name+'.log',name)}|{link('runs/'+name+'/memory.tsv',format(r['minimum_MiB'],'.2f'))}|"
                     f"{r['extra_swap_MiB']:.2f}|{r['peak_C']:.3f}|{r['exit']}|{r['voice_rows']}|{verdict}|")
    lines += ['', '实验 A 已启动四个服务，随后在首轮触发保护，未留下完整端到端结果。As 指定 KV 1536、预填充容量 256 并延迟加载后仍触发保护。Ac 在此基础上启用原生分词与 42 帧桶，仍使用 A 的 ASR 库。它虽正常退出，仍低于准入余量。'
              '这些证据限定于当前隔离条件，不能证明历史配置在所有条件下都无法运行。', '']
    for x, y in [(COMMON_B, 'hybrid16-common'), ('warm18B-turns', 'hybrid16-turns')]:
        left, right = runs[x], runs[y]
        lines += [f"- {link('runs/'+x+'/voice.jsonl',x)} 与 {link('runs/'+y+'/voice.jsonl',y)} 逐条匹配 {left['voice_rows']} 个输入 ID、哈希与 EOS 标志，客户端脚本相同。"
                  f"B / Ah 的错误数为 {left['errors']} / {right['errors']}，历史受损标记为 {left['compromised']} / {right['compromised']}。"]
    lines += ['', '行数一致仅说明送测输入可对照。延迟还须筛查错误、多次识别、重复回复、端点与历史完整性。历史受损从故障轮的下一轮开始标记，不能直接用总轮数扣除标记数推算有效配对。', '',
              '## 单模型实测', '', '两侧已核对运行环境与各自整机配置，按相同输入顺序配对。分列中位数和逐对差值中位数，单位为 ms。输出一致比较 ASR、LLM 的文本和 TTS 的原始 PCM 哈希。', '',
              '|测试|左侧|右侧|配对数|左中位|右中位|右减左中位|输出一致数|', '|---|---|---|---:|---:|---:|---:|---:|']
    for p in data['direct']:
        title, filename = {'wall_ms': ('ASR 请求往返', 'asr'), 'ttft_ms': ('LLM 首段文本', 'common'), 'first_ms': ('TTS 首包', 'results')}[p['metric']]
        labels = [link('runs/'+p[k]+'/'+filename+'.json',p[k]) for k in ['left','right']]
        lines.append(f"|{title}|{labels[0]}|{labels[1]}|{p['n']}|{p['medians'][0]:.2f}|{p['medians'][1]:.2f}|{p['paired_median_ms']:+.2f}|{p['same_output']}|")
    asr, _, tts = data['direct'][:3]
    lines += ['', f"- ASR 使用同一清单、PCM 模式、音频哈希及参考文本。按总编辑数除以总参考字数，A / B 字错率为 {asr['cer'][0]:.3%} / {asr['cer'][1]:.3%}。同源退化样本存在相关性。",
              f"- LLM 按 {link('llm/common.py')} 的请求哈希对齐，含固定历史、温度 0、上限 16 token，随机会话 ID 在哈希后添加。该测试无法代表自然多轮历史或 A 网关的 0.7 温度。",
              f"- TTS 留出集复核同一计划、探针、文字、轮次、voicepack 与输出 PCM。A / B 加权实时率为 {tts['weighted_rtf'][0]:.3f} / {tts['weighted_rtf'][1]:.3f}，"
              f"保留 {tts['issues'][0]} / {tts['issues'][1]} 条音频告警。首包可含静音，哈希不同比例无法单独判定音质。早期 5 句各 2 次仅作补充。",
              '- 本次对 Ah 只引用独立 ASR 的直接证据。共用二进制不足以把其他配置的单测时间归给 Ah 或 F32。本表未用整机某段耗时替代 F32 单测。', '',
              '## 复算与局限', '', f"在评估根目录运行 {link('integration37/provenance.py')}，例如 `python3 -B integration37/provenance.py --out reports/provenance37-next`。"
              '输出目录必须是新目录。传入 `--check` 和已有输出目录可逐字节校验复算结果。`--f32-run` 可指定新同步的同协议 F32 试跑编号。', '',
              f"同目录的 {link(out / 'provenance.json')} 列出完整哈希、环境差异、资源和配对结果。仅去除每批次变化的运行目录及 LLM PID 文件路径。早期 smokeA、ttsA、ttsB 缺少调用清单与守护脚本哈希，按日志、环境和已记录组件核对。"
              '其他历史批次也有不同守护脚本版本，当前代码仅用于解释配置，不回填历史缺失值。环境来自守护脚本写出的配置，无法证明父进程未设置其他变量。']
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=ROOT/'reports/provenance37')
    parser.add_argument('--check', action='store_true', help='compare in memory, never write')
    parser.add_argument('--f32-run', default='fitF32')
    args = parser.parse_args()
    require(re.fullmatch(r'fit[A-Za-z0-9_-]+', args.f32_run), 'invalid fit label')
    if not args.check and args.out.exists():
        parser.error('output already exists, use --check or select a fresh directory')
    evidence = collect(args.f32_run)
    results = {'report.md': report(evidence, args.out.resolve()), 'provenance.json': json.dumps(evidence, ensure_ascii=False,
               indent=2, sort_keys=True, allow_nan=False) + '\n'}
    if not args.check:
        args.out.mkdir(parents=True, exist_ok=False)
    for name, body in results.items():
        target = args.out / name
        if not args.check:
            with target.open('xb') as out:
                out.write(body.encode())
        require(target.read_bytes() == body.encode(), f'mismatch: {target}')
    print('OK', len(evidence['runs']), 'runs,', len(INPUTS), 'inputs,', args.out)


if __name__ == '__main__':
    main()
