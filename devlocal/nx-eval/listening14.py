"""Supplement frozen strict results with observable playback and failed-text scope."""
import argparse,hashlib,json,math,statistics,csv,wave,unicodedata
from pathlib import Path as P
from collections import defaultdict,Counter
from stages import reply_path

def sha(b):return hashlib.sha256(b).hexdigest()
def lexical(text):return any(unicodedata.category(c)[0] in 'LN' for c in text)
def punctuation(text):return bool(text.strip()) and all(c.isspace() or unicodedata.category(c)[0]=='P' for c in text)
def stats(values):
    v=sorted(values);return [len(v),round(statistics.median(v),2),round(v[math.ceil(len(v)*.95)-1],2)] if v else [0,None,None]

def classify(events,reported):
    bad=[e for e in events if e.get('failed') is True]
    if not events or (reported is not None and int(reported)!=len(bad)) or any(type(e.get('failed')) is not bool or not isinstance(e.get('text'),str) for e in events):return 'unknown'
    if not bad:return 'none'
    if all(punctuation(e['text']) for e in bad):return 'punctuation'
    return 'lexical' if any(lexical(e['text']) for e in bad) else 'other'

def collect(table,reads):
    records={};sources={};groups=defaultdict(list);out=[]
    for p in reads:
        for a in map(json.loads,(p/'readback.jsonl').read_text().splitlines()):
            if a['kind']!='voice':continue
            k=P(a['run']).name,a['line'],a['tag'];assert k not in records,k
            records[k]=(p,a)
    with table.open(encoding='utf-8-sig') as f:data=list(csv.DictReader(f))
    for r in data:
        if r['interrupt']=='True':continue
        src=P(r['source_path']);line=int(r['source_line']);key=src.name,line,r['tag']
        if src not in sources:
            raw=(src/'voice.jsonl').read_bytes();sources[src]=(sha(raw),list(map(json.loads,raw.splitlines())))
        digest,raw=sources[src];assert digest==r['source_voice_sha256']
        assert 1<=line<=len(raw)
        v=raw[line-1];assert (v['tag'],v['id'],v['sha256'],v['reply'])==(r['tag'],r['id'],r['sha256'],r['reply'])
        events=[x for _,x in v['events'] if x['type']=='tts_clause'];bad=[e for e in events if e.get('failed')]
        fault=classify(events,(v.get('metrics') or {}).get('tts_failed_clauses'))
        heard=None;rb='missing';w='';edits=None
        if r['pcm_sha256']:
            wav=src/(r['tag']+'.wav');assert wav.resolve().parent==src.resolve()
            with wave.open(str(wav),'rb') as f:
                assert f.getparams()[:3]==(1,2,24000) and sha(f.readframes(f.getnframes()))==r['pcm_sha256']
            w=wav.resolve().as_uri()
        if key in records:
            p,a=records[key];assert a['ref']==v['reply']
            rb=a['status'];heard=a.get('heard');edits=(a.get('score') or {}).get('edits')
            if w:
                assert a.get('pcm_sha256')==r['pcm_sha256'] and rb!='no_output'
            elif a.get('pcm_sha256'):
                # No timing hash for silent or mixed playback. Verify the original WAV
                # independently and keep the evidence outside the scored population.
                wav=src/(r['tag']+'.wav');assert wav.resolve().parent==src.resolve()
                with wave.open(str(wav),'rb') as f:
                    assert f.getparams()[:3]==(1,2,24000) and sha(f.readframes(f.getnframes()))==a['pcm_sha256']
                assert rb!='no_output'
                if rb=='ok':rb='unscored_audio'
            else:
                assert rb in ('no_output','error')
                if rb=='no_output':assert not v.get('timeline') and not (src/(r['tag']+'.wav')).exists()
            if (a.get('excluded') or v.get('multi_epoch') or v.get('barge') or v.get('error') or v['replies']!=1) and rb not in ('no_output','error'):rb='excluded'
            if rb!='ok' or not w:heard=edits=None
        # Timing only. Include setup and known acoustic failures, never infer intelligibility.
        valid=bool(w and r['web_sustained_ms'] and not json.loads(r['identity_problems']) and not v['multi_epoch'] and not v['error'] and v['replies']==1 and len(v['asr'])==1 and not v['early'])
        row=dict(arm=r['label'],batch=r['batch'],id=r['id'],source=src.name,line=line,sha256=r['sha256'],group=r['group'],eos=v['eos'],reference=r['ref'],asr=v['asr'],reply=r['reply'],path=reply_path(v),fault=fault,failed=[e.get('text') or '未知' for e in bad],tail=json.loads(r['tail_cuts']),retries=r['retries'],strict=r['performance']=='True',exclusions=json.loads(r['failures']),observed=valid,readback=rb,heard=heard,edits=edits,audio=w,pcm_sha256=r['pcm_sha256'])
        for k in ('pcm_ms','web_sustained_ms','speech_to_sustained_ms','web_underrun_ms','web_max_stall_ms','web_quiet_ms','final_ms'):
            row[k]=float(r[k]) if r.get(k) else None
        out.append(row);groups[r['label'],r['batch']].append(row)
    return out,groups

def describe(rows):
    good=[r for r in rows if r['observed']]; late=[r['web_max_stall_ms'] for r in good if r['web_max_stall_ms'] is not None]
    return dict(total=len(rows),observed=len(good),strict=sum(r['strict'] for r in rows),paths=Counter(r['path'] for r in rows),failed=Counter(r['fault'] for r in rows),tail_flags=sum(bool(r['tail']) for r in rows),reads=Counter(r['readback'] for r in rows),gaps=[len(late)]+[sum(x>t for x in late) for t in [0,100,300]],**{k:stats(r[k] for r in good if r[k]!=None) for k in ('pcm_ms','web_sustained_ms','speech_to_sustained_ms','web_underrun_ms','web_max_stall_ms','web_quiet_ms')})

def main():
    p=argparse.ArgumentParser();p.add_argument('table',type=P);p.add_argument('out',type=P);p.add_argument('--read',type=P,nargs='*',default=[]);a=p.parse_args()
    rows,groups=collect(a.table,a.read);summaries={'/'.join(k):describe(v) for k,v in groups.items()};a.out.mkdir(parents=True,exist_ok=False)
    head=['# 逐轮复听索引','','点击轮次可播放原始连续 PCM。文件不含到包断流。时间按网页排播重建，单位为毫秒。','', '可测要求身份匹配、一次识别和回答、有持续首响、无提前触发和多轮混音。包括历史设置轮及有声但内容可能不完整的回答。原严格结果独立保留。空白表示缺证。回读有识别误差。','']
    for k,rr in groups.items():
        s=summaries['/'.join(k)]; print(k,s['observed'],s['strict'],s['failed'],s['web_sustained_ms'],s['gaps']);head.extend(['## '+' · '.join(k),'','| 轮次 | 识别 | 回复 | 回读 | 失败分句 | 首响 | 累计断流 |','|---|---|---|---|---|---:|---:|'])
        for r in rr:
            cells=[f"[{r['id']}]({r['audio']})" if r['audio'] else r['id'],' / '.join(r['asr']),r['reply'],r['heard'] or '',('状态未知 ' if r['fault']=='unknown' else '')+' / '.join(r['failed'])]+[round(r[f]) if r['observed'] and r[f]!=None else '' for f in ('web_sustained_ms','web_underrun_ms')]
            head.append('| '+' | '.join(str(v).replace('|','\\|').replace('\n',' ') for v in cells)+' |')
        head.append('')
    (a.out/'listen.md').write_text('\n'.join(head));(a.out/'listen.json').write_text(json.dumps(dict(summary=summaries,rows=rows,hashes={str(p):sha(p.read_bytes()) for p in [a.table,P(__file__)]+[x/'readback.jsonl' for x in a.read]}),ensure_ascii=False,indent=2,allow_nan=False))
if __name__=='__main__':main()
