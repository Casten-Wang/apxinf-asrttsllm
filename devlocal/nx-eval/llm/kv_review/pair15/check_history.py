#!/usr/bin/env python3
"""Re-evaluate source-bound fit transcripts and replay Ac's pure trim on existing turns only."""
import ast
import json
import sys
from types import SimpleNamespace
sys.dont_write_bytecode=True
import compare as c


FIT={'fitAh06':('Ah','f5a9e7d43b1506b96ace79c69370ca8aa4387898d714730426f4e8c9c0d8c36a'),
     'fitC11v13':('C11','9008340c9b372f66dc3ae872d9d8fed8e68dc8f91f79455694e3eeeb8442e87e')}


def fit(label):
    arm,digest=FIT[label]
    path=c.RUN/label
    app,_=c.identity(path,arm,False)
    audit=c.engine(path,app)
    c.require(audit['aligned'] and audit['voice_sha256']==digest,'review changed fit run '+label)
    return dict(label=label,arm=arm,app=app,connections=audit['connections'],policy=audit['policy'],issues=audit['issues'],
                last_counter=audit['last_counter'],records=[{k:r[k] for k in ('id','source','reason','cached','counter','gap_hits','ttft_ms','asr','reply')} for r in audit['records']])


def ac_trim():
    # Load only this pinned, dependency-free method. Never import or start a gateway.
    source=c.ROOT/'apps/Ac/gateway/session_orchestrator.py'
    c.require(c.hashfile(source)=='39ebe726d4bb2638361cc5e6dc3bdaf2ba556413e54dd6b0acea1eb1992e7769','Ac gateway changed')
    method,=[n for n in ast.walk(ast.parse(source.read_text())) if isinstance(n,ast.FunctionDef) and n.name=='_trim_history']
    ns={'__builtins__':dict(int=int,len=len,sum=sum)}
    exec(compile(ast.Module(body=[method],type_ignores=[]),str(source),'exec'),ns)
    return ns['_trim_history']


def replay(records):
    trim=ac_trim()
    state=SimpleNamespace(history=[dict(role='system',content='')])
    trace=[]
    for x in records:
        c.require(x['source']=='model' and x['asr'] and x['reply'] and x['seq']==len(trace)+1,'need contiguous finished turns for replay')
        state.history.append(dict(role='user',content=x['asr'],turn=x['seq']))
        trim(state)
        h=state.history[1:]
        trace.append(dict(turn=x['seq'],messages=len(h),chars=sum(len(m['content']) for m in h),
                          first=[h[0]['role'],h[0]['turn']],users=[m['turn'] for m in h if m['role']=='user']))
        state.history.append(dict(role='assistant',content=x['reply'],turn=x['seq']))
        trim(state)
    return trace


def review():
    output={'fit':[fit(label) for label in FIT],'sessions':{}}
    for label in ('matchB-turns-01','matchB-turns-02'):
        path=c.RUN/label
        if not path.is_dir():
            output['sessions'][label]=None
            continue
        meta,data=c.read_archive(path,'B')
        result=dict(policy=meta['policy'],issues=meta['issues'],stats=c.stats(data),
                    text=[{k:r.get(k) for k in ('id','asr','reply','lexical','assistant_only','reason','counter_delta','gap_hits')} for r in data])
        if all(x['source']=='model' and x['seq']==i and x['asr'] and x['reply'] for i,x in enumerate(data,1)):
            result['Ac_replay_of_B_text']=replay(data)
        output['sessions'][label]=result
    return output


if __name__=='__main__':print(json.dumps(review(),ensure_ascii=False,indent=2))
