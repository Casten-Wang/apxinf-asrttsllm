"""Read-only verification of archived hard/common tables, optionally a B/C11 common report."""
import csv, hashlib, json, math, statistics, sys, unicodedata
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if not __debug__:
    raise RuntimeError('Run without -O')


def table(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def edits(ref, hyp):
    def norm(t):
        return ''.join(c for c in unicodedata.normalize('NFKC',t).casefold()
                       if not (c.isspace() or unicodedata.category(c).startswith('P')))
    a, b = norm(ref), norm(''.join(hyp))
    v = list(range(len(b)+1))
    for i, x in enumerate(a, 1):
        u = [i]
        for j, y in enumerate(b, 1):
            u.append(min(v[j]+1, u[-1]+1, v[j-1]+int(x!=y)))
        v = u
    return v[-1], len(a)


def dist(values):
    x = sorted(float(v) for v in values if v not in ('', None))
    assert all(map(math.isfinite,x))
    return [len(x), round(statistics.median(x),2), round(x[math.ceil(.95*len(x))-1],2)] if x else [0,None,None]


def describe(rows):
    return dict(n=len(rows), exact=sum(r['edit']==0 for r in rows), edits=sum(r['edit'] for r in rows),
                chars=sum(r['chars'] for r in rows), sustained=dist(r['web_sustained_ms'] for r in rows),
                corrected=dist(r['speech_to_sustained_ms'] for r in rows),
                gaps300=sum(int(r['web_stalls_300'] or 0) for r in rows),
                rows300=sum(int(r['web_stalls_300'] or 0)>0 for r in rows),
                tails=sum(bool(json.loads(r['tail_cuts'])) for r in rows),
                tail_known=sum(r['tail_known'] for r in rows),
                retry_known=sum(r['retry_known'] for r in rows),
                retry_events=sum(int(r['retries']) for r in rows),
                retry_rows=sum(int(r['retries'])>0 for r in rows),
                gap_ms=round(sum(float(r['web_underrun_ms'] or 0) for r in rows),2),
                pcm_ms=round(sum(float(r['audio_ms'] or 0) for r in rows),2),
                replacement=sum('�' in r['reply'] for r in rows))


def audit(folder, expected, n):
    data = table(folder/'rows.csv')
    assert {r['label'] for r in data} == set(expected)
    groups, stats = {}, {}
    for label, name in expected.items():
        payload = (ROOT/'runs'/name/'voice.jsonl').read_bytes()
        sha = hashlib.sha256(payload).hexdigest()
        raw = list(map(json.loads, payload.splitlines()))
        rr = [r for r in data if r['label']==label]
        assert len(rr)==len(raw)==n and len({r['id'] for r in rr})==n
        assert sorted(int(r['source_line']) for r in rr)==list(range(1,n+1))
        for r in rr:
            v = raw[int(r['source_line'])-1]
            assert sha==r['source_voice_sha256'] and not json.loads(r['identity_problems'])
            assert all(r[k]==v[k] for k in ('id','sha256','ref','tag','reply')) and json.loads(r['asr'])==v['asr']
            assert not v['eos'] and r['warmup']=='False'
            r['edit'],r['chars'] = edits(v['ref'],v['asr'])
            assert [r['edit'],r['chars']]==[int(r['asr_edits']),int(r['asr_chars'])]
            r['observed'] = bool(r['pcm_sha256'] and r['web_sustained_ms'] and not v['error']
                                 and not v['multi_epoch'] and v['replies']==len(v['asr'])==1 and not v['early'])
            r['reasons'] = json.loads(r['failures'])
            r['strict'] = r['performance']=='True'
            assert r['strict']==(not r['reasons'])
            r['no_turn'] = 'no turn' in str(v['error'])
            if r['no_turn']:
                assert not (v.get('timeline') or v.get('pcm_ms') is not None or v['asr'] or v['replies'])
            r['active'] = v.get('voice_ms') is not None
            clauses = [e for _, e in v['events'] if e['type']=='tts_clause']
            assert int(r['retries'])==sum(max(0,(e.get('attempts') or 1)-1) for e in clauses)
            complete = bool(clauses) and (v.get('metrics') or {}).get('clauses',len(clauses))==len(clauses) and all(e.get('clause_idx')==i for i,e in enumerate(clauses))
            r['retry_known'] = complete and all(type(e.get('attempts')) is int and e['attempts']>0 for e in clauses)
            r['tail_known'] = complete and all(type(e.get('tail_cut')) is bool for e in clauses)
        groups[label] = {r['id']:r for r in rr}
        stats[label] = dict(planned=n, active=sum(r['active'] for r in rr),
            no_turn=Counter(r['condition'] for r in rr if r['no_turn']),
            all_asr={k:v for k,v in describe(rr).items() if k in ('n','exact','edits','chars')},
            observed=describe([r for r in rr if r['observed']]),strict=describe([r for r in rr if r['strict']]),
            events=Counter(s for r in rr for s in r['reasons']),
            affected=Counter(s for r in rr for s in sorted(set(r['reasons']))),
            excluded=[r['id'] for r in rr if not r['strict']])
    if len(expected)==2:
        a,b = groups.values()
        assert a.keys()==b.keys() and all(a[k]['sha256']==b[k]['sha256'] for k in a)
        pairs = table(folder/'stage_pairs.csv')
        assert {r['id'] for r in pairs}=={k for k in a if a[k]['strict'] and b[k]['strict']} and len(pairs)==len({r['id'] for r in pairs})
        for r in pairs:
            k = r['id']
            assert [r['baseline'],r['candidate']]==list(expected) and r['eligible']=='True'
            assert r['history_sha256_a']==r['history_sha256_b'] and r['history_sha256_a']
            assert math.isclose(float(r['web_sustained_ms']),float(b[k]['web_sustained_ms'])-float(a[k]['web_sustained_ms']),abs_tol=1e-6)
        medians = [statistics.median(float(side[r['id']]['web_sustained_ms']) for r in pairs) for side in (a,b)]
        stats['paired'] = dict(sustained_delta=dist(r['web_sustained_ms'] for r in pairs),
            sustained_medians=medians, difference_of_medians=round(medians[1]-medians[0],2),
            slower=sum(float(r['web_sustained_ms'])>0 for r in pairs),
            faster=sum(float(r['web_sustained_ms'])<0 for r in pairs),
            delta_underrun=dist(r['web_underrun_ms'] for r in pairs),
            delta_end=dist(r['web_end_ms'] for r in pairs),
            **{k:sum(r[k]=='True' for r in pairs) for k in ('strict_model','same_reply','same_asr','any_local')},
            model_same_clauses=sum(r['strict_model']==r['same_clauses']=='True' for r in pairs))
    return stats


def main():
    h = audit(ROOT/'reports/hard27/hard',{'B':'warm14B-hard'},44)
    m = audit(ROOT/'reports/cross21/common',{'Ah':'hybrid16-common','B':'warm14B-common'},25)
    assert h['B']['no_turn']=={'noise0':8,'mixed':3} and h['B']['active']==33
    assert h['B']['observed']['n']==31 and h['B']['strict']['n']==30
    assert m['Ah']['affected']['thinking_before_last_active_input']==10 and m['B']['excluded']==['w_30s']
    out = {'hard':h,'common':m}
    folder = Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/'reports/common27/common'
    out['common_B_C11'] = audit(folder,{'B':'warm14B-common','C11':'warm17C-common'},25)
    assert out['common_B_C11']['B']==m['B']
    print(json.dumps(out,ensure_ascii=False,indent=2,sort_keys=True,allow_nan=False))


if __name__=='__main__':
    main()
