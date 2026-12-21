"""Cap offline fault injection. No actual sockets, signals, models or hardware.
Run with python3 -B -W error tts/cap_review/check_cap.py [--patched].
"""
import asyncio, copy, hashlib, json, os, subprocess, sys, tempfile
from pathlib import Path
from statistics import median
from types import SimpleNamespace as NS
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CAP = ROOT/'apps/Cap'
sys.path[:0]=[str(ROOT),str(ROOT/'tts/extra'),str(CAP/'gateway')]
import playout
import check_history_audio as h
from check_history_audio import tx, wiretest as w
from clause_splitter import AdaptiveClauseSplitter

ENV = {**json.loads((ROOT/'runs/fitZP04/env.json').read_text()),**json.loads((ROOT/'CapP.json').read_text())}
ENV.update(LLM_STOP_DURING_TTS='0', LLM_PID_FILE='', GW_METRICS_JSONL='')
PATCH = HERE/'delivery.patch'

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def gateway(patched):
    path=CAP/w.GW
    if patched:
        with tempfile.TemporaryDirectory(dir=HERE) as d:
            dest=Path(d)/w.GW;dest.parent.mkdir();dest.write_bytes(path.read_bytes())
            run=subprocess.run(['patch','-F','0','-p1','-i',str(PATCH)], cwd=d,check=True,capture_output=True,text=True)
            assert not any(x in run.stdout.lower() for x in ['offset','fuzz'])
            cls=tx.gateway(dest)
    else:cls=tx.gateway(path)
    cls.__init__.__globals__.update(np=w.np,AdaptiveClauseSplitter=AdaptiveClauseSplitter,print=lambda *a,**kw:None,
        httpx=NS(AsyncClient=lambda **k:tx.HTTP('ok'),Timeout=lambda *a,**kw:None))
    cls.worker=staticmethod(w.worker((CAP/w.WORKER).read_text()))
    return cls

class WS(h.UI):
    def __init__(self, fault):
        super().__init__();self.fault=fault;self.fail=fault=='final';self.block=fault=='cancel_final';self.calls=0
    async def send_bytes(self, packet):
        self.calls+=1
        if self.fault=='cancel_pcm':
            self.enter.set();await self.release.wait()
        if self.fault=='bytes' or self.fault=='drop_second' and self.calls==2:
            raise ConnectionResetError('lost binary frame')
        await super().send_bytes(packet)


def session(cls,fault,kv=True):
    s=cls(WS(fault),NS(hop_size=256),'mock','mock','mock')
    fixture=h.session(cls,'ok',kv)
    # Keep the real clause splitter, candidates, WS methods and actual 150 ms buffer.
    for name in ('_make_clause_splitter','_tts_robust_candidates','_edge_tts_prebuffer_ms','ws'):
        del fixture.__dict__[name]
    s.__dict__.update(fixture.__dict__)
    assert s._edge_tts_prebuffer_ms==150 and s._tts_robust_candidates('猕猴桃。')[0]=='猕猴桃。'
    return s

async def single(cls,mode,kind,kv=True,local=False):
    s=session(cls,kind,kv);before=copy.deepcopy(s.history);error=None;seen=[]
    prompt='打开灯' if local else h.QUESTION
    s._echo_guard=True;s._echo_append_audio=lambda b,sr:seen.append(b)
    case=kind if kind in ('stall','incomplete','exception','short_body','bad_status','timeout','silent','retry') else 'ok'
    # The runner emits two safe PCM chunks per clause. Generate a second clause
    # for a partial write. Silence triggers the real 640 ms cutoff and retries.
    answer={'drop_second':'猕猴桃。还有苹果。','no_clause':'……'}.get(kind,tx.ANSWER)
    calls=[]
    def worker(req,ignored,enabled,reuse):
        calls.append(json.loads(req)['text'])
        status=('silent' if len(calls)==1 else 'ok') if case=='retry' else case
        return cls.worker(req,status,enabled,reuse)
    s.worker=worker
    class Wire(w.Wire):
        def reset(self,synthesize,cases,enabled,reuse):
            super().reset(synthesize,cases*16,enabled,reuse)
    with patch.object(w,'Wire',Wire),patch.object(tx,'ANSWER',answer):
        task=asyncio.create_task(h.run_turn(s,mode,case,prompt))
        try:
            if kind.startswith('cancel_'):
                await asyncio.wait_for(s.ws.enter.wait(),1)
                s.epoch+=1
                await s._cancel_active('client_barge_in')
            await task
        except asyncio.CancelledError:
            assert kind.startswith('cancel_') and task.cancelled();error='cancelled'
        except ConnectionError as exc:error=str(exc)
    assert s._spec_turn is None and s._tts_inflight==0 and s._tts_idle.is_set()
    assert cls.__init__.__globals__['_global_tts_state']()['inflight']==0
    status=('unchanged' if before==s.history else 'notice' if s.history[-1]==h.NOTICE else 'reply')
    if status=='reply':assert s.history[-1]['content']==(s._no_tool(prompt)[1] if local else answer)
    finals=s.ws.finals
    row=dict(mode=mode,kind=kind,local=local,kv=kv,history=status,err=error,final=len(finals),pcm_packets=len(s.ws.audio),
        echo_packets=len(seen),pcm_bytes=sum(map(len,s.ws.audio)),requests=calls,kv_retained=kv and s._kv_id=='A')
    if kind=='bytes' and not local:
        # Reuse a still-open connection after an injected failed binary write.
        # A real permanent disconnect would destroy this session.
        s.ws=WS('ok');s._client=tx.HTTP('ok');s.worker=cls.worker
        await h.turn(s,'direct','ok',h.NEXT)
        row['reply_in_next_request']=h.ANSWER in s._client.calls[0]['messages']
    if kind in ('incomplete','short_body','exception','stall','timeout','bad_status','silent'):
        assert status=='notice' and len(finals)==1 and (not kv or not row['kv_retained']),row
        if kind=='silent':assert not s.ws.audio and len(calls)==len(s._tts_robust_candidates(answer)),row
        else:assert len(calls)==1 and b''.join(s.ws.audio)==(w.TAIL if kind=='stall' else w.PFX),row
    if kind in ('ok','retry'):
        assert status=='reply' and len(finals)==1 and b''.join(s.ws.audio)==w.ALL,row
        assert len(calls)==(2 if kind=='retry' else 1)
    return row

async def run(cls,patched):
    results=[]
    for mode in h.MODES:
        for kv in (True,False):
            for kind in ('ok','bytes','cancel_pcm','final','cancel_final','no_clause','retry','silent','incomplete','exception','stall','short_body','timeout','bad_status'):
                row=await single(cls,mode,kind,kv);results.append(row)
                if kind in ('bytes','cancel_pcm','final','cancel_final'):
                    should_reject=patched or kind=='cancel_pcm'
                    assert row['history']==('unchanged' if should_reject else 'reply'),row
                    if should_reject:assert not row['kv_retained'] and not row['final'] and row['err'],row
                    if kind=='bytes':assert row['reply_in_next_request']==(not patched),row
                    if patched:assert row['pcm_packets']==row['echo_packets'],row
                if kind=='no_clause':assert row['history']==('notice' if patched else 'reply'),row
        if mode!='pre':
            row=await single(cls,mode,'drop_second');results.append(row)
            assert row['pcm_packets']==(1 if patched else 2) and len(row['requests'])==2 and row['history']==('unchanged' if patched else 'reply'),row
    for kind in ('ok','bytes','cancel_pcm','final','cancel_final','incomplete'):
        row=await single(cls,'direct',kind,local=True);results.append(row)
        if kind not in ('ok','incomplete'):assert row['history']=='unchanged' and not row['kv_retained'],row
    return results


def evidence():
    rows=[]
    for name in ('fitZP04','devZ23'):
        folder=ROOT/'runs'/name
        for line in (folder/'voice.jsonl').read_text().splitlines():
            r=json.loads(line);m=r['metrics'];assert m['spec_adopt']==1 and not r['error'] and not r['multi_epoch']
            clauses=[e for _,e in r['events'] if e['type']=='tts_clause']
            assert len(clauses)==m['clauses'] and all(not c['failed'] and not c['tail_cut'] for c in clauses)
            a=playout.calculate(folder,r);assert abs(playout.calculate(folder,r,0)['web_end_ms']-r['play_end_ms'])<.02
            rows.append(dict(run=name,id=r['id'],final_ms=r['final_ms'],pcm_sha=a['pcm_sha256'],clauses=len(clauses),
                retries=sum(c['attempts']-1 for c in clauses),active_tail_ms=round(a['web_last_ms']-r['final_ms'],2),
                queue_ms=round(a['web_end_ms']-r['final_ms'],2)))
    assert len(rows)==16
    return rows

if __name__=='__main__':
    assert sys.argv[1:] in ([],['--patched']) and __debug__
    patched=bool(sys.argv[1:]);source={k:sha(CAP/k) for k in (w.GW,w.WORKER,'gateway/clause_splitter.py')}
    with patch.dict(os.environ,ENV,clear=True):
        cls=gateway(patched)
        async def main():return await asyncio.wait_for(run(cls,patched),timeout=20)
        results=asyncio.run(main())
    assert all(sha(CAP/k)==v for k,v in source.items())
    dev=evidence();tails=[r['active_tail_ms'] for r in dev]
    print(len(results),'tests, patched =',patched,'development clauses',sum(r['clauses'] for r in dev),'retries',sum(r['retries'] for r in dev))
    print('last active minus final (ms) min/median/max',min(tails),median(tails),max(tails))
    for r in results:
        if r['mode']=='live' and r['kv']:print(r['kind'],r['history'],r['final'],r['pcm_packets'],r['echo_packets'],r['err'])
    data=dict(source=source,patch=sha(PATCH) if patched else None,dev=dev,results=results)
    (HERE/('after.json' if patched else 'before.json')).write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
