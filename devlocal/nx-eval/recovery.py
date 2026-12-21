#!/usr/bin/env python3
"""Same-connection interruption, response and follow-up on the isolated gateway.

Under the existing NX lock: python3 guard.py B recoveryB all 'recovery.py p_stop b_en echo'
No IDs selects the four speech interruptions, three backchannels and echo.
All times are client monotonic milliseconds from starting each case. Audio
scheduling models web/index.html. It cannot measure a device's hardware latency.
"""
import argparse
import asyncio
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path
import struct
import time
import unicodedata
import wave

import numpy as np

URL = 'ws://127.0.0.1:18400/ws/voice'
STORY, FOLLOW = 'w04_story', 'w00_weather'
DEFAULT = ('p_stop','p_cancel','p_wrong_wait','p_switch_weather','b_en','b_dui','b_haode','echo')
LIMITS_MS = dict(onset=8000, asr=8000, response=60000, follow=45000, drain=200)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def norm(s):
    return ''.join(c for c in unicodedata.normalize('NFKC',s).casefold()
                   if not c.isspace() and not unicodedata.category(c).startswith('P'))


def save_wav(path, pcm, sr):
    with wave.open(str(path),'wb') as f:
        f.setparams((1,2,sr,0,'NONE',''))
        f.writeframes(pcm)


def first_active(data, sr):
    # 10 ms blocks above -40 dBFS RMS, same threshold as voice.py.
    n=sr//100
    block=data[:len(data)//n*n].astype(float).reshape(-1,n)
    hits=np.flatnonzero(np.mean(block*block,axis=1)>(32768*.01)**2)
    return int(hits[0])*10 if len(hits) else None


class Trace:
    def __init__(self, key):
        self.start=time.monotonic()
        self.key=key
        self.current=0
        self.head=0.
        self.order=0
        self.state=None
        self.raw=defaultdict(list)
        self.queue=[]
        self.injected=bytearray()
        self.row=dict(id=key, expect_cut=key.startswith('p_'), events=[], timeline=[], issues=[],
                      active_at_inject=False, follow_attempted=False, stages={}, input_hashes={})

    def now(self):
        return (time.monotonic()-self.start)*1000

    def event(self,t,obj):
        kind=obj['type']
        epoch=obj.get('epoch',0)
        if type(epoch) is not int or epoch<0 or (
                kind in ('state','asr_final','llm_final','barge_in') and 'epoch' not in obj):
            raise ValueError('invalid or missing epoch')
        if kind=='state' and not isinstance(obj.get('state'),str):
            raise ValueError('missing or invalid state')
        if kind in ('asr_final','llm_final') and not isinstance(obj.get('text',''),str):
            raise ValueError('missing or invalid text')
        self.order+=1
        e=dict(obj,at_ms=t,order=self.order)
        self.row['events'].append(e)
        self.current=max(self.current,epoch)
        if e['type']=='state':
            self.state=e.get('state')
        if e['type']=='error':
            self.row['issues'].append('gateway_error')
        if e['type']=='barge_in':
            # Browser stops *all* scheduled AudioBufferSourceNodes at notification.
            e['cancelled_queue_ms']=sum(max(0,p['end_ms']-max(t,p['begin_ms'])) for p,_ in self.queue)
            for p,_ in self.queue:
                if p['end_ms']>t:
                    p['end_ms']=max(t,p['begin_ms'])
            self.head=t

    def packet(self,t,msg):
        if len(msg)<=8 or len(msg)%2:
            raise ValueError('invalid binary message length')
        epoch,sr=struct.unpack_from('<II',msg)
        if sr!=24000:
            raise ValueError(f'bad PCM sample rate {sr}')
        self.order+=1
        pcm=msg[8:]
        self.raw[epoch].append(pcm)
        p=dict(order=self.order,at_ms=t,epoch=epoch,nbytes=len(pcm),accepted=epoch==self.current)
        self.row['timeline'].append(p)
        if not p['accepted']:
            return
        # Web Audio inserts 20 ms when the scheduled head has fallen behind.
        begin=t+20 if self.head<t else self.head
        self.head=begin+len(pcm)/48
        samples=np.frombuffer(pcm,'<i2')
        offset=first_active(samples,24000)
        p.update(begin_ms=begin,end_ms=self.head,onset_ms=None if offset is None else begin+offset)
        self.queue.append((p,samples))

    def played(self, start, n, epoch):
        times=start+np.arange(n)/16
        samples=np.zeros(n)
        for p,data in reversed(self.queue):
            if p['end_ms']<=start:
                break
            if p['epoch']!=epoch or p['begin_ms']>times[-1]:
                continue
            mask=(times>=p['begin_ms']) & (times<p['end_ms'])
            samples[mask]=np.interp((times[mask]-p['begin_ms'])*24,np.arange(len(data)),data)
        return np.rint(samples).astype('<i2')

    def active(self,t):
        if not self.queue or self.head<=t or self.state!='speaking':
            return False
        first=self.queue[0][0]['epoch']
        onset=next((p['onset_ms'] for p,_ in self.queue if p['epoch']==first and p['onset_ms'] is not None),None)
        if onset is None or t<onset+180 or self.current!=first:
            return False
        if any(e['type']=='llm_final' for e in self.row['events']):
            return False
        if first_active(self.played(t-10,160,first),16000) is None:
            return False
        self.row.update(story_epoch=first,story_onset_ms=onset,active_at_inject=True,
                        inject_ms=t,inject_order=self.order,inject_after_onset_ms=t-onset,queued_at_inject_ms=self.head-t)
        return True

    def events(self,kind,epoch=None,after=-1,before=float('inf')):
        return [e for e in self.row['events'] if e['type']==kind and after<e['order']<before
                and (epoch is None or e.get('epoch')==epoch)]

    def cut(self):
        return next((e for e in self.events('barge_in',after=self.row.get('inject_order',0),
                    before=self.row.get('follow_order',float('inf'))+1)
                    if e.get('reason')=='speech_barge_in'),None)

    def complete(self,epoch,now):
        finals=self.events('llm_final',epoch)
        return bool(finals and any(e['state']=='idle' for e in self.events('state',epoch,finals[-1]['order']))
                    and now>=self.head+LIMITS_MS['drain'] and self.current==epoch and self.state=='idle')

    def response(self, epoch, after, before, input_end, ref=None):
        if epoch is None:
            return dict(epoch=None,ok=False,issues=['missing_epoch'])
        asrs=self.events('asr_final',epoch,after,before)
        packets=[p for p in self.row['timeline'] if after<p['order']<before and p['epoch']==epoch and p['accepted']]
        finals=self.events('llm_final',epoch,after,before)
        idle=[e for e in self.events('state',epoch,after,before) if e['state']=='idle']
        issues=[]
        text=asrs[0].get('text','') if asrs else ''
        if len(asrs)!=1 or not norm(text):
            issues.append('missing_or_multiple_asr')
        if ref and norm(ref)!=norm(text):
            issues.append('asr_mismatch')
        onset=next((p['onset_ms'] for p in packets if p['onset_ms'] is not None and p['onset_ms']<p['end_ms']),None)
        if onset is None:
            issues.append('no_audible_pcm')
        reply=finals[0].get('text','') if finals else ''
        if len(finals)!=1 or not reply.strip():
            issues.append('missing_or_multiple_final')
        if not idle:
            issues.append('no_idle')
        if asrs and packets and finals and idle and not (
                asrs[0]['order']<packets[0]['order']<=packets[-1]['order']<finals[0]['order']<idle[-1]['order']):
            issues.append('out_of_order')
        if asrs and asrs[0]['at_ms']<input_end-80:
            issues.append('early_endpoint')
        if any(e.get('failed') for e in self.events('tts_clause',epoch,after,before)):
            issues.append('tts_failed_clause')
        return dict(epoch=epoch,ok=not issues,issues=issues,asr=text,reply=reply,
                    asr_ms=asrs[0]['at_ms']-input_end if asrs else None,
                    pcm_ms=packets[0]['at_ms']-input_end if packets else None,
                    onset_ms=onset-input_end if onset is not None else None,
                    final_ms=finals[0]['at_ms']-input_end if finals else None,
                    idle_ms=idle[-1]['at_ms']-input_end if idle else None,
                    playout_end_ms=packets[-1]['end_ms']-input_end if packets else None)

    def assess(self, refs):
        r=self.row
        errors=r['issues']
        story=r.get('story_epoch')
        # follow_order is the last event seen BEFORE sending the follow-up.
        floor=r.get('follow_order',float('inf'))
        boundary=floor+1
        cut=self.cut()
        if not r['active_at_inject']:
            errors.append('no_injection')
        if story is not None:
            old_asr=self.events('asr_final',story,before=r['inject_order']+1)
            if len(old_asr)!=1 or norm(old_asr[0].get('text',''))!=norm(refs[STORY]):
                errors.append('story_asr_mismatch')
            if old_asr and old_asr[0]['order']>=self.queue[0][0]['order']:
                errors.append('story_pcm_before_asr')
            if bool(cut)!=r['expect_cut']:
                errors.append('false_cut' if cut else 'missed_cut')
            r['cut_ms']=cut['at_ms']-r['inject_ms'] if cut else None
            r['stale_packets']=0
            r['stale_bytes']=0
            if cut:
                if cut['epoch']<=story:
                    errors.append('invalid_cut_epoch')
                stale=[p for p in r['timeline'] if p['order']>cut['order'] and p['epoch']<cut['epoch']]
                r.update(stale_packets=len(stale),stale_bytes=sum(p['nbytes'] for p in stale),
                         cut_epoch=cut['epoch'],cancelled_queue_ms=cut['cancelled_queue_ms'])
                if stale:
                    errors.append('stale_audio')
                if self.events('llm_final',story):
                    errors.append('cancelled_story_finalized')
                if self.events('llm_delta',story,cut['order']):
                    errors.append('stale_text')
                arrivals=self.events('asr_final',after=cut['order'],before=boundary)
                new=[e for e in arrivals if e['epoch']>cut['epoch']]
                if len(arrivals)!=len(new):
                    errors.append('stale_asr')
                epoch=new[0]['epoch'] if new else None
                if len(new)!=1:
                    errors.append('unexpected_successor_count')
                r['response']=self.response(epoch,cut['order'],boundary,r.get('inject_end_ms',r['inject_ms']))
            else:
                r['response']=self.response(story,0,boundary,r['story_end_ms'],refs[STORY])
                if self.events('asr_final',after=r['inject_order'],before=boundary):
                    errors.append('unexpected_new_turn')
            expected=r['response']['epoch']
            since=cut['order'] if cut else 0
            if any(since<p['order']<boundary and p['epoch']!=expected for p in r['timeline']):
                errors.append('unexpected_response_pcm_epoch')
            if any(e['epoch']!=expected for e in self.events('llm_final',after=since,before=boundary)):
                errors.append('unexpected_response_final_epoch')
            if not r['response']['ok']:
                errors.append('response_incomplete')
        if len(self.events('barge_in'))!=int(bool(cut)):
            errors.append('unexpected_barge')
        if any(not p['accepted'] for p in r['timeline']):
            errors.append('rejected_pcm')
        r['follow_ok']=False
        if r['follow_attempted'] and 'follow_end_ms' in r:
            candidates=self.events('asr_final',after=floor)
            epoch=candidates[0]['epoch'] if candidates else None
            r['follow']=self.response(epoch,floor,float('inf'),r['follow_end_ms'],refs[FOLLOW])
            if len(candidates)!=1 or epoch<=r['follow_floor']:
                errors.append('follow_epoch_mismatch')
            if any(p['order']>floor and (p['epoch']!=epoch or not p['accepted']) for p in r['timeline']):
                errors.append('follow_unexpected_pcm')
            if any(e['epoch']!=epoch for e in self.events('llm_final',after=floor)):
                errors.append('follow_unexpected_final')
            if any(e['order']>floor and e['type'] in ('barge_in','error') for e in r['events']):
                errors.append('follow_interrupted')
            if epoch is not None and not self.complete(epoch,self.now()):
                errors.append('follow_not_drained')
            if not r['follow']['ok']:
                errors.append('follow_incomplete')
            r['follow_ok']=not any(e.startswith('follow_') or e=='session_error' for e in errors)
        else:
            errors.append('follow_not_completed')
        r['passed']=not errors
        return r


async def send(ws,tr,stage,data):
    start=tr.now()
    late=0.
    for i in range(0,len(data),512):
        deadline=start+min(i+512,len(data))/32
        await asyncio.sleep(max(0,(deadline-tr.now())/1000))
        await ws.send(data[i:i+512])
        late=max(late,tr.now()-deadline)
    end=tr.now()
    tr.row['stages'][stage]=dict(start_ms=start,end_ms=end,max_late_ms=late,bytes=len(data))
    return end


async def pump(ws,tr,stage,limit,check):
    start=tr.now()
    i=0
    while tr.now()-start<limit:
        i+=1
        await asyncio.sleep(max(0,(start+i*16-tr.now())/1000))
        await ws.send(bytes(512))
        now=tr.now()
        if check(now):
            tr.row['stages'][stage]=dict(start_ms=start,end_ms=now,silence_frames=i)
            return True
    tr.row['stages'][stage]=dict(start_ms=start,end_ms=tr.now(),silence_frames=i)
    tr.row['issues'].append(stage+'_timeout')
    return False


async def wait_response(ws,tr,follow=False):
    r=tr.row
    start=r['follow_end_ms'] if follow else r['inject_end_ms']
    stage='follow' if follow else 'response'
    def check(now):
        cut=tr.cut()
        if not follow and not cut:
            return tr.complete(r['story_epoch'],now) and now-start>=1600
        floor=r['follow_floor'] if follow else cut['epoch']
        order=r['follow_order'] if follow else cut['order']
        asr=[e for e in tr.events('asr_final',after=order) if e['epoch']>floor]
        if not asr:
            if now-start>=LIMITS_MS['asr']:
                r['issues'].append(stage+'_asr_timeout')
                return True
            return False
        ep=asr[-1]['epoch']
        if tr.complete(ep,now) and now-start>=1600:
            return True
        if tr.current==ep and tr.state=='idle' and now-start>=1600 and not tr.events('llm_final',ep):
            r['issues'].append(stage+'_idle_without_final')
            return True
        return False
    return await pump(ws,tr,stage,LIMITS_MS[stage],check)


async def scenario(ws,tr,audio):
    r=tr.row
    await send(ws,tr,'lead',bytes(512*12))
    r['story_end_ms']=await send(ws,tr,'story',audio[STORY])
    if not await pump(ws,tr,'onset',LIMITS_MS['onset'],tr.active):
        return
    if tr.key=='echo':
        late=0.
        for i in range(64):
            due=r['inject_ms']+(i+1)*16
            await asyncio.sleep(max(0,(due-tr.now())/1000))
            block=tr.played(due-16-80,256,r['story_epoch'])
            b=np.rint(block*.2512).astype('<i2').tobytes()
            await ws.send(b)
            tr.injected.extend(b)
            late=max(late,tr.now()-due)
        r['inject_end_ms']=tr.now()
        r['stages']['injection']=dict(start_ms=r['inject_ms'],end_ms=tr.now(),max_late_ms=late,bytes=len(tr.injected))
    else:
        tr.injected.extend(audio[tr.key])
        r['inject_end_ms']=await send(ws,tr,'injection',bytes(tr.injected))
    r['input_hashes']['injection']=sha(tr.injected)
    await wait_response(ws,tr)
    # Never silently force a reset or switch sockets when recovery stalls.
    if tr.head+LIMITS_MS['drain']>tr.now() or tr.state!='idle':
        r['issues'].append('unsafe_follow_while_busy')
        return
    r.update(follow_attempted=True,follow_floor=tr.current,follow_order=tr.order,
             follow_start_ms=tr.now(),follow_after_drain_ms=tr.now()-tr.head)
    r['follow_end_ms']=await send(ws,tr,'follow_input',audio[FOLLOW])
    await wait_response(ws,tr,True)


async def session(ws,tr,audio):
    ready=json.loads(await asyncio.wait_for(ws.recv(),5))
    if ready['type']!='ready':
        raise ValueError('expected ready')
    tr.event(tr.now(),ready)
    async def receive():
        while True:
            msg=await ws.recv()
            t=tr.now()
            if isinstance(msg,bytes):
                tr.packet(t,msg)
            else:
                tr.event(t,json.loads(msg))
            if tr.order>10000:
                raise ValueError('event limit exceeded')
    reader=asyncio.create_task(receive())
    sender=asyncio.create_task(scenario(ws,tr,audio))
    try:
        await asyncio.wait((reader,sender),return_when=asyncio.FIRST_COMPLETED)
        if reader.done():
            await reader
        await sender
    finally:
        reader.cancel()
        sender.cancel()
        await asyncio.gather(reader,sender,return_exceptions=True)


async def main(ids):
    import websockets
    from corpus import load
    options={'proxy':None} if int(websockets.__version__.split('.')[0])>=15 else {}
    catalog={c['id']:c for c in json.loads(Path('catalog.json').read_text())}
    refs={k:catalog[k]['ref'] for k in (STORY,FOLLOW)}
    if len(set(ids))!=len(ids) or any(catalog.get(k,{}).get('group')!='interrupt' for k in ids):
        raise ValueError('Expected distinct interrupt IDs in catalog')
    out=Path(os.environ['RUN_DIR'])
    results=[]
    with (out/'recovery.jsonl').open('x') as stream:
        for key in ids:
            tr=Trace(key)
            r=tr.row
            try:
                audio={}
                for name in (STORY,FOLLOW,key):
                    if name=='echo':
                        continue
                    pcm=load(catalog[name]['path']).tobytes()
                    if not 0<len(pcm)<=4*32000 or sha(pcm)!=catalog[name]['sha256']:
                        raise ValueError('unexpected input '+name)
                    audio[name]=pcm
                    r['input_hashes'][name]=sha(pcm)
                async with websockets.connect(URL,open_timeout=5,close_timeout=1,max_size=2**20,max_queue=8,**options) as ws:
                    await asyncio.wait_for(session(ws,tr,audio),135)
            except Exception as exc:
                r.update(error=repr(exc)[:500])
                r['issues'].append('session_error')
            tr.assess(refs)
            r['elapsed_ms']=tr.now()
            r['files']={}
            for ep,blocks in tr.raw.items():
                raw=b''.join(blocks)
                path=out/f'recovery_{key}_epoch{ep}.wav'
                save_wav(path,raw,24000)
                r['files'][path.name]=sha(raw)
            if tr.injected:
                path=out/f'recovery_{key}_inject.wav'
                save_wav(path,tr.injected,16000)
                r['files'][path.name]=sha(tr.injected)
            print(json.dumps(r,ensure_ascii=False),file=stream,flush=True)
            print(key,r['passed'],r.get('cut_ms'),r['issues'],flush=True)
            results.append({k:v for k,v in r.items() if k not in ('timeline','events','stages','files')})
    report=dict(script_sha256=sha(Path(__file__).read_bytes()),url=URL,refs=refs,limits_ms=LIMITS_MS,
                cases=results, n=len(results), passed=sum(r['passed'] for r in results),
                issues=dict(Counter(k for r in results for k in r['issues'])),
                follow_ok=sum(r['follow_ok'] for r in results),
                notes='Times in response/follow are relative to end of the corresponding input. '
                      'Without cut, response describes the original story. WAVs contain raw packets by epoch, '
                      'including dropped packets. Queue models 20 ms Web Audio restart and immediate cancellation. '
                      'Injection ASR is checked for presence, not correctness. Follow requires exact normalized ASR. '
                      'Inspect all issues. A probe exit of zero only indicates collection finished.')
    (out/'recovery_summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ids',nargs='*',default=list(DEFAULT))
    asyncio.run(main(parser.parse_args().ids))
