#!/usr/bin/env python3
"""Bounded voice wire checks. Run under the isolated NX guard, or --self-test offline.

python3 guard.py B wireB all 'wire.py'
python3 -B wire.py --self-test

One connection at a time. Odd lengths are binary WebSocket message boundaries,
not TCP fragmentation. Packet send times are client timestamps. No mic/speaker.
A failed probe is retained as a row so guard can finish and preserve all results.
"""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import random
import struct
import time
import unicodedata

URL = 'ws://127.0.0.1:18400/ws/voice'
CASES = ('sentinel_pre','odd','jitter','pause','burst','silence','odd_reset',
         'reset_active','reconnect','sentinel_post')
SHORT, STORY = 'n02_short_command', 'w04_story'
CLOCK = time.monotonic


def sha(data):
    return hashlib.sha256(data).hexdigest()


def norm(text):
    return ''.join(c for c in unicodedata.normalize('NFKC', text).casefold()
                   if not c.isspace() and not unicodedata.category(c).startswith('P'))


def plan(data, mode):
    """Deadlines in seconds. The pause shifts all subsequent packets without adding samples."""
    rng = random.Random(18400)
    offset, i, last = 0, 0, 0.
    while offset < len(data):
        size = (511,513)[i%2] if mode=='odd' else 512
        end = min(len(data),offset+size)
        deadline = end/32000
        if mode=='jitter':
            deadline += rng.uniform(-.007,.007)
        if mode=='pause' and offset >= len(data)//2:
            deadline += .240
        if mode=='burst':
            deadline = min(len(data), ((i//4)+1)*2048)/32000
        last = max(last, deadline)
        yield last, data[offset:end]
        offset, i = end, i+1


def audible(pcm):
    # Match voice.py's 10 ms RMS threshold. Include partial last block.
    for i in range(0,len(pcm),480):
        block = pcm[i:i+480]
        if sum(v*v for v, in struct.iter_unpack('<h',block)) > len(block)//2*(.01*32768)**2:
            return True
    return False


class Probe:
    def __init__(self, mode, source, ref, data):
        self.start = CLOCK()
        self.mode, self.data = mode, data
        self.first = asyncio.Event()
        self.idle = asyncio.Event()
        self.done = asyncio.Event()
        self.sent = hashlib.sha256()
        self.received = hashlib.sha256()
        self.ready_epoch = self.audio_epoch = self.ack = None
        self.reset_sent = self.recovering = False
        self.row = dict(case=mode, source=source, ref=ref, input_sha256=sha(data), input_bytes=len(data),
                        events=[], tx=[], asr=[], finals=[], audio_packets=0, audio_bytes=0,
                        audible_packets=0, in_flight_packets=0, leak_packets=0, leak_bytes=0,
                        stale_after_ack=0, errors=[], leak_observed=False)

    def ms(self):
        return round(1000*(CLOCK()-self.start),3)

    def event(self, kind, **info):
        if len(self.row['events'])>=800:
            raise ValueError('event limit')
        self.row['events'].append(dict(ms=self.ms(), type=kind, **info))

    def incoming(self, message):
        r = self.row
        if isinstance(message,bytes):
            if len(message)<=8 or len(message)%2:
                raise ValueError('bad PCM length')
            epoch,sr = struct.unpack_from('<II',message)
            if sr!=24000:
                raise ValueError(f'unexpected sample rate {sr}')
            pcm = message[8:]
            self.received.update(pcm)
            active = audible(pcm)
            if self.audio_epoch is None:
                self.audio_epoch=epoch
                r['first_pcm_ms']=self.ms()
            if active:
                r.setdefault('first_audible_packet_ms', self.ms())
                self.first.set()
            r['audio_packets']+=1
            r['audio_bytes']+=len(pcm)
            r['audible_packets']+=int(active)
            stale = self.ack is not None and epoch<self.ack
            leak = (self.mode=='silence' or epoch<=self.ready_epoch or epoch!=self.audio_epoch
                    or (self.mode=='odd_reset' and not self.recovering)
                    or (self.mode=='reset_active' and self.ack is not None) or stale
                    or (self.recovering and epoch<=self.ack))
            if self.reset_sent and self.ack is None:
                r['in_flight_packets']+=1
            if leak:
                r['leak_packets']+=1
                r['leak_bytes']+=len(pcm)
                r['leak_observed']=True
            r['stale_after_ack']+=int(stale)
            self.event('pcm', epoch=epoch, sr=sr, n=len(pcm), audible=active, leak=leak)
            return
        obj=json.loads(message)
        kind,epoch=obj['type'],obj.get('epoch')
        self.event(kind, **{k:obj[k] for k in ('epoch','reason','state','trigger','clause_idx','failed') if k in obj})
        if kind=='error':
            raise ValueError(f'gateway error {message[:300]}')
        if kind=='asr_final':
            r['asr'].append(obj['text'])
            r.setdefault('asr_epochs',[]).append(epoch)
        if kind=='llm_final':
            r['finals'].append(obj['text'])
            self.done.set()
        if kind=='tts_clause' and obj.get('failed'):
            r['errors'].append('failed_clause')
        if kind=='barge_in' and obj.get('reason')!='reset':
            r['errors'].append('unexpected_barge')
        if self.reset_sent and epoch is not None:
            floor = self.audio_epoch if self.audio_epoch is not None else self.ready_epoch
            reset = kind=='barge_in' and obj.get('reason')=='reset'
            idle = kind=='state' and obj.get('state')=='idle'
            if epoch>floor and (reset or idle) and self.ack is None:
                self.ack=epoch
                r.update(reset_epoch=epoch, ack_ms=self.ms(), ack_kind=kind)
            if reset and epoch==self.ack:
                r['cancel_confirmed']=True
            if idle and epoch==self.ack:
                self.idle.set()

    async def listen(self, ws):
        while True:
            self.incoming(await ws.recv())

    async def binary(self,ws,data,section,profile='normal'):
        start=CLOCK()
        for due, part in plan(data,profile):
            await asyncio.sleep(max(0,start+due-CLOCK()))
            await ws.send(part)
            self.sent.update(part)
            self.row['tx'].append([section,len(part),round((start+due-self.start)*1000,3),self.ms()])

    async def control(self,ws,kind):
        self.event('send_'+kind)
        await ws.send(json.dumps({'type':kind}))

    async def reset(self,ws):
        self.reset_sent=True
        self.row['reset_ms']=self.ms()
        await self.control(ws,'reset')
        await asyncio.wait_for(self.idle.wait(),2)
        await asyncio.sleep(.90 if self.mode=='reset_active' else .25)
        self.row['observed_after_ack_ms']=self.ms()-self.row['ack_ms']

    async def act(self,ws):
        if self.mode=='silence':
            await self.binary(ws,self.data,'silence')
            await self.control(ws,'end_of_speech')
            await asyncio.sleep(1.3)
            return
        if self.mode=='odd_reset':
            await self.binary(ws,b'\x7f','dangling_byte')
            await self.reset(ws)
            self.recovering=True
            self.event('same_socket_recovery')
        await self.binary(ws,bytes(512*12),'lead')
        await self.binary(ws,self.data,'speech',self.mode)
        self.row['input_end_ms']=self.ms()
        await self.binary(ws,bytes(512*31),'tail')
        await self.control(ws,'end_of_speech')
        if self.mode=='reset_active':
            await self.first.wait()
            if self.done.is_set():
                raise ValueError('already finished before cancellation')
            await self.reset(ws)
        else:
            await self.done.wait()
            await asyncio.sleep(.18)

    async def session(self,ws):
        ready=json.loads(await ws.recv())
        if ready.get('type')!='ready' or not isinstance(ready.get('epoch'),int):
            raise ValueError('missing ready')
        self.ready_epoch=ready['epoch']
        self.event('ready',epoch=self.ready_epoch)
        reader=asyncio.create_task(self.listen(ws))
        sender=asyncio.create_task(self.act(ws))
        try:
            await asyncio.wait((reader,sender),return_when=asyncio.FIRST_COMPLETED)
            if reader.done():
                await reader
            await sender
        finally:
            for task in (reader,sender):
                task.cancel()
            await asyncio.gather(reader,sender,return_exceptions=True)

    def finish(self):
        r=self.row
        r.update(elapsed_ms=self.ms(), sent_pcm_sha256=self.sent.hexdigest(),
                 received_pcm_sha256=self.received.hexdigest(), sent_bytes=sum(x[1] for x in r['tx']))
        issues=r['errors']
        if r['leak_observed']:
            issues.append('audio_leak')
        if self.mode=='silence':
            if r['asr'] or r['finals'] or any(e['type'] in ('llm_delta','tts_clause') for e in r['events']):
                issues.append('response_to_silence')
        else:
            r['asr_exact']=len(r['asr'])==1 and norm(r['asr'][0])==norm(r['ref'])
            if not r['asr_exact']:
                issues.append('asr_mismatch')
            if not r['audible_packets']:
                issues.append('no_audible_pcm')
            if self.audio_epoch is not None and r.get('asr_epochs') and self.audio_epoch!=r['asr_epochs'][0]:
                issues.append('asr_audio_epoch_mismatch')
            if self.mode=='reset_active':
                if not r.get('cancel_confirmed') or not self.idle.is_set():
                    issues.append('missing_reset_confirmation')
                if r['finals']:
                    issues.append('cancelled_turn_finalized')
            elif len(r['finals'])!=1 or not r['finals'][0].strip():
                issues.append('missing_or_multiple_final')
            if self.mode=='odd_reset' and not self.idle.is_set():
                issues.append('missing_idle')
        r['passed']=not issues
        return r


async def main():
    import websockets
    from corpus import load
    out=Path(os.environ['RUN_DIR'])
    if (out/'wire_summary.json').exists():
        raise FileExistsError('Use a fresh guard run')
    catalog={c['id']:c for c in json.loads(Path('catalog.json').read_text())}
    sources={}
    for key in (SHORT,STORY):
        row=catalog[key]
        data=load(row['path']).tobytes()
        if sha(data)!=row['sha256'] or not 0<len(data)<=3*32000:
            raise ValueError('unexpected input '+key)
        sources[key]=(key,row['ref'],data)
    async def connect(p):
        # websockets >=15 follows system proxies by default. Keep this loopback-only.
        options = {'proxy':None} if int(websockets.__version__.split('.')[0])>=15 else {}
        async with websockets.connect(URL,open_timeout=3,close_timeout=.4,max_size=512*1024,
                                      max_queue=8,compression=None,**options) as ws:
            await p.session(ws)
    start=CLOCK()
    results={}
    with (out/'wire.jsonl').open('x') as f:
        for mode in CASES:
            source=(None,'',bytes(512*80)) if mode=='silence' else sources[STORY if mode=='reset_active' else SHORT]
            p=Probe(mode,*source)
            try:
                await asyncio.wait_for(connect(p),4 if mode=='silence' else 9 if mode=='reset_active' else 12)
            except Exception as exc:
                p.row['errors'].append(repr(exc)[:500])
            row=p.finish()
            print(json.dumps(row,ensure_ascii=False),file=f,flush=True)
            print(mode,row['passed'],row['errors'],row['elapsed_ms'],flush=True)
            results[mode]={k:row[k] for k in ('passed','errors','elapsed_ms','leak_observed','leak_packets','in_flight_packets')}
    passed=lambda k:results[k]['passed']
    summary=dict(url=URL,elapsed_s=CLOCK()-start,script_sha256=sha(Path(__file__).read_bytes()),
                 tested=len(results),passed=sum(passed(k) for k in CASES),
                 sentinels_ok=passed('sentinel_pre') and passed('sentinel_post'),
                 recovery_ok=passed('reconnect'), cancellation_and_recovery_ok=passed('reset_active') and passed('reconnect'),
                 same_socket_recovery_ok=passed('odd_reset'),cases=results,
                 tx_columns=['section','bytes','target_ms','sent_ms'],
                 limits='Local WebSocket messages only. Leakage observed through reset ack + 900 ms or silence EOS + 1300 ms. '
                        'No speaker playback or long-run guarantees. Check errors before interpreting zero leaks.')
    (out/'wire_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')


def self_test():
    data=bytes(range(256))*237+bytes(128)
    for mode in CASES:
        frames=list(plan(data,mode))
        assert b''.join(x for _,x in frames)==data
        times=[t for t,_ in frames]
        assert times==sorted(times)
        if mode=='odd':
            assert [len(x) for _,x in frames[:2]]==[511,513]
        if mode=='pause':
            assert max(b-a for a,b in zip(times,times[1:]))>.25
        if mode=='jitter':
            assert frames==list(plan(data,mode)) and frames!=list(plan(data,'normal'))
        if mode=='burst':
            assert times[0]==times[3]<times[4]
    packet=lambda epoch:struct.pack('<II',epoch,24000)+struct.pack('<h',1500)*240
    def replay(mode):
        p=Probe(mode,'sample','你好',data)
        p.ready_epoch=0
        return p
    def emit(p,kind,epoch,**obj):
        p.incoming(json.dumps(dict(type=kind,epoch=epoch,**obj)))
    p=replay('silence');assert p.finish()['passed']
    p=replay('silence');p.incoming(packet(1));assert p.finish()['leak_observed']
    for leak in (False,True):
        p=replay('reset_active');emit(p,'asr_final',1,text='你好！');p.incoming(packet(1));p.reset_sent=True
        p.incoming(packet(1));emit(p,'barge_in',2,reason='reset');emit(p,'state',2,state='idle')
        if leak:
            p.incoming(packet(1))
        r=p.finish();assert r['passed']==(not leak) and r['in_flight_packets']==1 and r['stale_after_ack']==int(leak)
    p=replay('odd_reset');p.reset_sent=True;emit(p,'state',1,state='idle');p.recovering=True
    emit(p,'asr_final',2,text='你好');p.incoming(packet(2));emit(p,'llm_final',2,text='好');assert p.finish()['passed']
    assert not audible(bytes(480)) and len(CASES)<=12
    print('Offline pacing, isolation, leakage and recovery checks passed')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--self-test',action='store_true',help='offline, no network, no files')
    if parser.parse_args().self_test:
        self_test()
    else:
        asyncio.run(main())
