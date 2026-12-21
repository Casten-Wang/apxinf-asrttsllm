"""Audit only the frozen heldout.py TCP worker runs, offline.

python3 -B tts/clauses_audit/direct.py --out NEW_FOLDER --coverage-only runs/hold03B
python3 -B tts/clauses_audit/direct.py --out NEW_FOLDER --rb runs/RB runs/LEFT runs/RIGHT
"""
import argparse
from collections import Counter, defaultdict
import csv
from itertools import combinations
import json
import math
from pathlib import Path
import sys

import audit as base
from direct_render import markdown

heldout, rb = base.heldout, base.rb
FIELDS = ('first_ms','first_active5_ms','raw_voice_ms','raw_sustained_ms','raw_sustained5_ms',
          'raw_underrun_ms','raw_max_stall_ms','raw_all_stall_ms','total_ms','audio_ms','rtf')


def inventory(roots, paths):
    files = [Path(__file__), base.HERE/'direct_render.py', base.HERE/'audit.py', base.HERE/'render.py',
             base.TTS/'heldout.py', base.TTS/'thermal.py', base.TTS/'readback_report.py', base.TTS/'tts_probe.py',
             base.TTS/'extra/pcm_compare.py', base.ROOT/'readback/readback.py', base.ROOT/'readback/score.py',
             base.ROOT/'playout.py', *(p if p.suffix == '.jsonl' else p/'readback.jsonl' for p in paths)]
    for root in roots:
        files.extend(root/f for f in ('results.json','heldout.json','plan.json','references.json','tts.log',
                                       'invocation.json','sha.json','env.json'))
        files.extend(root.glob('thermal*'))
    return {str(p):base.digest(p) for p in files if p.is_file()}


def pacing(root, payload, commands, notes):
    path = root/'thermal.jsonl'
    direct = 'thermal.py direct' in ' '.join(str(c) for c in commands)
    if not path.is_file():
        if direct:
            notes.append(root.name+' 缺少预先控温记录，无法核对等待时长。')
        return dict(status='missing' if direct else 'unrecorded'), []
    records = [json.loads(s) for s in path.read_text().splitlines() if s.strip()]
    attempts = payload['attempts']
    n = len(attempts)
    if (n and attempts[-1]['status']=='started' and len(records)==n-1):
        notes.append(root.name+' 末条已登记，尚无控温放行记录。')
    else:
        base.require(len(records)==n, '控温放行记录与尝试账本不一致')
    for i,r in enumerate(records,1):
        base.require(r['index']==i and type(r['start_mC']) is int and 10000<=r['start_mC']<=75800
                     and type(r['before_mC']) is int and 10000<=r['before_mC']<84000
                     and math.isfinite(r['wait_s']) and r['wait_s']>=0, '控温记录顺序、温度或等待值异常')
    return dict(status='logged', path=str(path), count=len(records), wait_s=sum(r['wait_s'] for r in records),
                start_max_C=max((r['start_mC']/1000 for r in records),default=None)), records


def load(root, index, coverage, notes):
    # Use the registered plan and attempt checks, including the original worker-log alignment.
    # Apply the shared readback checks only once, after independently replaying packet measurements.
    with base.patch.dict(sys.modules, readback_report=rb):
        native = heldout.audit(root, [])
    notes.extend(root.name+' '+s for s in native['notes'] if not s.startswith('未提供读回数据'))
    source = root/'results.json'
    payload = json.loads(source.read_bytes())
    ledger = {r['key']:r for r in payload['attempts']}
    packet_rows = {r['key']:(i,r) for i,r in enumerate(payload['rows'])}
    issues = defaultdict(list)
    for key, value in native['issues']:
        base.require(key in payload['texts'], '意外的问题记录')
        issues[key].append(str(value))
    inv = root/'invocation.json'
    commands = json.loads(inv.read_bytes()).get('commands',[]) if inv.is_file() else []
    info = dict(source=str(source), commands=commands, manifest=native['manifest'], issues=native['issues'])
    info['pacing'], admissions = pacing(root,payload,commands,notes)
    rows = []
    for pos,item in enumerate(native['rows']):
        key = item['key']
        pcm = root/'pcm'/(item['tag']+'.pcm')
        r = {k:item[k] for k in ('run','key','tag','round','category','attempt','valid')}
        r.update(source=str(source), status=item['attempt'], attempt_error=ledger.get(key,{}).get('error'))
        if pos < len(admissions):
            r['pacing'] = admissions[pos]
        rows.append(r)
        if item['attempt']=='captured':
            i, rec = packet_rows[key]
            r.update(row_index=i, sha256=rec['sha256'])
            try:
                base.require(item['valid'], '原始 PCM 校验未通过')
                x, values = base.validate(pcm, rec)
                base.require(len(x)>0, '直连采集意外返回空文件')
            except (OSError, KeyError, IndexError, TypeError, ValueError) as exc:
                r.update(valid=False, status='invalid', validation_error=str(exc))
        if coverage:
            continue
        r.update(text=item['text'], spoken=item['spoken'], group=item['category'], pcm=str(pcm),
                 flags=list(item['flags'])+issues[key], complete=item['complete'] if r['valid'] else None,
                 silent=None, eligible=False, observed_failure=None)
        if not r['valid']:
            r['flags'].append(r.get('validation_error') or r.get('attempt_error') or r['status'])
            base.attach(r, index, None)
            continue
        r.update({k:v for k,v in values.items() if not k.startswith('web_')})
        silent = None if len(x)<120 and x.any() else not r['active5_ms'] and not r['active10_ms']
        # Keep long but measurable onsets and underruns in distributions.
        bad = r['complete'] is False or r['active10_ms']<100 or r['raw_sustained_ms'] is None
        status = ('silent' if silent else 'incomplete' if r['complete'] is False else 'short_or_transient'
                  if bad else 'unknown_eos' if r['complete'] is None else 'measured')
        r.update(silent=silent, eligible=not bad, status=status, observed_failure=bad,
                 packet_count=len(rec['packet_samples']), first_audio_ms=rec['packet_samples'][0]/24)
        if r.get('raw_stalls_300'):
            r['flags'].append('发声期间断流超过 300 ms')
        if r['complete'] is None:
            r['flags'].append('工作进程结束状态未知')
        if silent is None:
            r['flags'].append('非零音频不足 5 ms')
        base.attach(r, index, x)
        r['flags'] = list(dict.fromkeys(r['flags']))
    return info, rows


def coverage_counts(rows):
    attempts = Counter(r['attempt'] for r in rows)
    return dict(expected=len(rows), attempted=len(rows)-attempts['unattempted'], captured=attempts['captured'],
                valid=sum(r['valid'] for r in rows), invalid=sum(r['status']=='invalid' for r in rows),
                failed=attempts['failed'], started=attempts['started'], unattempted=attempts['unattempted'])


def weighted(rows, after_first=False):
    rows = [r for r in rows if r['valid'] and (not after_first or r['packet_count']>1)]
    total = sum(r['total_ms']-(r['first_ms'] if after_first else 0) for r in rows)
    audio = sum(r['audio_ms']-(r['first_audio_ms'] if after_first else 0) for r in rows)
    return dict(n=len(rows), total_ms=total, audio_ms=audio, rtf=total/audio if audio else None)


def summarize(rows, coverage=False):
    s = coverage_counts(rows)
    if coverage:
        return s
    measured = [r for r in rows if r['eligible']]
    valid = [r for r in rows if r['valid']]
    stats = base.playout.stats
    stalls = [r for r in valid if 'raw_stalls' in r]
    s.update(status=Counter(r['status'] for r in rows), eligible=len(measured),
             worker_complete=sum(r['complete'] is True for r in valid),
             worker_incomplete=sum(r['complete'] is False for r in valid),
             worker_unknown=sum(r['complete'] is None for r in valid),
             observed_failures=sum(r['observed_failure'] is True for r in valid),
             failed_or_invalid=s['failed']+s['invalid']+sum(r['observed_failure'] is True for r in valid),
             incomplete_ledger=s['started']+s['unattempted'],
             acoustic_issues=sum('audio' in r['flags'] for r in rows),
             timing={k:stats(r.get(k) for r in measured) for k in FIELDS},
             all_timing={k:stats(r.get(k) for r in valid) for k in FIELDS},
             silent=sum(r['silent'] is True for r in valid),
             stall_denominator=len(stalls), stall_rows=sum(bool(r['raw_stalls']) for r in stalls),
             stall_count=sum(r['raw_stalls'] for r in stalls), stall_ms=sum(r['raw_underrun_ms'] for r in stalls),
             stall_rows100=sum(bool(r['raw_stalls_100']) for r in stalls),
             stall_rows300=sum(bool(r['raw_stalls_300']) for r in stalls),
             long_pause_rows=sum(bool(r.get('pauses_1200')) for r in valid),
             all_weighted=weighted(valid), weighted=weighted(measured), after_first=weighted(measured,True),
             eos_weighted=weighted([r for r in measured if r['complete'] is True]),
             rb_status=Counter(r['rb_status'] for r in rows), basis=Counter(r['score_basis'] for r in rows),
             spoken=base.scores(rows,'spoken'), literal=base.scores(rows,'literal'))
    return s


def pair(left,right):
    # Shared matching enforces identical key, literal and fixed spoken reference.
    p, details = base.paired(left,right)
    both = [(x,y) for x,y in zip(left,right) if x['eligible'] and y['eligible']]
    for d,x,y in zip(details,left,right):
        d.update(left_attempt=x['attempt'], right_attempt=y['attempt'],
                 left_sustained_ms=x.get('raw_sustained_ms'),right_sustained_ms=y.get('raw_sustained_ms'),
                 left_stalls=x.get('raw_stalls'), right_stalls=y.get('raw_stalls'))
    p['delta'] = {k:p['delta'][k] for k in FIELDS if k in p['delta']}
    for d in details:
        for k in set(base.METRICS).difference(FIELDS):
            d.pop(k,None)
    for label,after in [('weighted',False),('after_first',True)]:
        sample = [(x,y) for x,y in both if not after or min(x['packet_count'],y['packet_count'])>1]
        a,b = [weighted([item[i] for item in sample],after) for i in (0,1)]
        p[label] = dict(n=len(sample),left=a,right=b,delta=b['rtf']-a['rtf'] if sample else None)
    p['stall_rows'] = [sum(bool(t[i]['raw_stalls']) for t in both) for i in (0,1)]
    return p, details


def audit(roots, paths=(), coverage=False):
    roots, paths = [p.resolve() for p in roots], [p.resolve() for p in paths]
    base.require(roots and len({r.name for r in roots})==len(roots),'运行目录名须唯一')
    if any(p.name=='hold03B' for p in roots):
        base.require(coverage, 'hold03B 为中断批次，仅可用 --coverage-only 核对采集覆盖')
    base.require(not coverage or not paths, '覆盖核验无需回读')
    sha = inventory(roots,paths)
    notes = []
    index = {} if coverage else rb.readbacks(paths,notes)
    runs, groups, sources, rows = {}, {}, {}, []
    for root in roots:
        name = root.name
        sources[name], items = load(root,index,coverage,notes)
        rows.append(items)
        runs[name] = summarize(items,coverage)
        groups[name] = {label:summarize([r for r in items if r['category']==label],coverage)
                        for _,label,_ in heldout.GROUPS}
    pairs, details = [], []
    if not coverage:
        for left,right in combinations(rows,2):
            summary,matched = pair(left,right)
            pairs.append(summary)
            details.extend(matched)
    base.require(inventory(roots,paths)==sha,'采集清单或日志在审计过程中变化，须重跑')
    return dict(scope='heldout_direct',coverage_only=coverage,plan_sha256=heldout.PIN, notes=notes,
                runs=runs,groups=groups,sources=sources,pairs=pairs,rows=sum(rows,[]),pair_rows=details,sha256=sha)


def flat(d, prefix=''):
    for k,v in d.items():
        name = prefix+k
        if isinstance(v,dict):
            yield from flat(v,name+'_')
        else:
            yield name,json.dumps(v,ensure_ascii=False) if isinstance(v,list) else v


def review_rows(result):
    labels = dict(captured='已采集', invalid='校验失败', failed='请求失败', started='已登记未结束',
                  unattempted='未开始', silent='无活跃', incomplete='合成未正常结束',
                  short_or_transient='过短或无持续发声', unknown_eos='结束未知', measured='可计时')
    for r in result['rows']:
        data = {'运行':r['run'], '键':r['key'], '类别':r['category'], '状态':labels[r['status']],
                '校验通过':r['valid'], '原始清单':r['source'], '清单索引':r.get('row_index')}
        if not result['coverage_only']:
            data.update({'可计时':r['eligible'], '首包毫秒':r.get('first_ms'),
                         '首个持续音毫秒':r.get('raw_sustained_ms'), '首个持续音五毫秒窗':r.get('raw_sustained5_ms'),
                         '活跃期间断流次数':r.get('raw_stalls'), '活跃期间断流毫秒':r.get('raw_underrun_ms'),
                         '总耗时毫秒':r.get('total_ms'), '音频毫秒':r.get('audio_ms'), '实时率':r.get('rtf'),
                         '控温等待秒':r.get('pacing',{}).get('wait_s'), '输入':r['text'], '预定读法':r['spoken'],
                         '回读状态':r['rb_status'], '回读文本':r.get('heard'), '计分依据':r['score_basis'],
                         '发音编辑数':(r['spoken_score'] or {}).get('edits'), '字面编辑数':(r['literal_score'] or {}).get('edits'),
                         '复核提示':'，'.join(r['flags']), '录音':r['pcm'], '回读证据':r.get('rb_source')})
        yield data


def save(result, out):
    md = markdown(result)
    payload = json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)
    out.mkdir(parents=True,exist_ok=False)
    (out/'direct.md').write_text(md,encoding='utf8')
    (out/'direct.json').write_text(payload+'\n',encoding='utf8')
    tables = dict(review=list(review_rows(result)),summary=[dict(run=name,**s) for name,s in result['runs'].items()],
                  groups=[dict(run=name,category=cat,**s) for name,g in result['groups'].items() for cat,s in g.items()],
                  rows=result['rows'],pairs=result['pairs'],pair_rows=result['pair_rows'])
    for name,records in tables.items():
        if not records:
            continue
        records = [dict(flat(r)) for r in records]
        with (out/(name+'.csv')).open('x',encoding='utf-8-sig',newline='') as stream:
            writer = csv.DictWriter(stream,fieldnames=list(dict.fromkeys(k for r in records for k in r)))
            writer.writeheader()
            writer.writerows(records)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runs',type=Path,nargs='+')
    parser.add_argument('--rb',action='append',default=[],type=Path)
    parser.add_argument('--coverage-only',action='store_true')
    parser.add_argument('--out',type=Path,required=True)
    args = parser.parse_args()
    result = audit(args.runs,args.rb,args.coverage_only)
    save(result,args.out)
    for name,s in result['runs'].items():
        print(name,'valid',s['valid'],'/',s['expected'],'failed',s['failed'],'started',s['started'],'unattempted',s['unattempted'])
    print(args.out/'direct.md')


if __name__=='__main__':
    main()
