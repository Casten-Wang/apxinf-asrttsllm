"""Local Z replay. Generate an opt-in, observation-only worker diff. Never open a socket."""
import ast
import asyncio
import difflib
import json
from unittest.mock import patch
import numpy as np
import review as q

z=q.z
SOURCE=q.ROOT/'apps/Z'/z.WORKER
FOLDER=q.HERE/'latency'
PATCH=q.HERE/'quiet400_shadow.patch'


def modified():
    src=SOURCE.read_text()
    insert='''class QuietPrefixShadow(SilenceLimit):
    """Observe two exact 24 kHz packets without changing any stop decision."""
    def __init__(self, *args):
        super().__init__(*args)
        self.packets = 0
        self.peak = 0
        self.at400 = None

    def observe(self, pcm):
        self.packets += 1
        if self.packets <= 2:
            if pcm.size != (3840, 5760)[self.packets - 1]:
                self.peak = 32768  # different packetization, outside the experiment
            else:
                self.peak = max(self.peak, abs(int(pcm.min())), abs(int(pcm.max())))
            if self.packets == 2 and self.peak <= 16:
                self.at400 = time.perf_counter()
        super().observe(pcm)


'''
    edits=[('def read_request(conn: socket.socket):',insert+'def read_request(conn: socket.socket):'),
           ('    return request["text"].strip(), limit, completion', '''    if (completion and limit is not None and options == [0.01, 640, 1200]
            and os.environ.get("TTS_QUIET400_SHADOW") == "1"):
        limit = QuietPrefixShadow(*options)
    return request["text"].strip(), limit, completion'''),
           ('    return status if completion else b""','''    if isinstance(limit, QuietPrefixShadow) and limit.at400 is not None:
        delta = (time.perf_counter() - limit.at400) * 1000
        print(f"[quiet400] peak={limit.peak} chunks={limit.packets} "
              f"later_strong={int(limit.voiced)} status={status!r} rest_ms={delta:.1f}", flush=True)
    return status if completion else b""''')]
    for before,after in edits:
        q.require(src.count(before)==1,'worker drift')
        src=src.replace(before,after)
    return src


def diff():
    return ''.join(difflib.unified_diff(SOURCE.read_text().splitlines(True),modified().splitlines(True),
                                        fromfile='a/'+z.WORKER,tofile='b/'+z.WORKER))


def worker():
    # Keep exactly the production implementation, omitting imports of model code and main().
    tree=ast.parse(modified())
    tree.body=[t for t in tree.body if isinstance(t,(ast.Import,ast.ImportFrom,ast.ClassDef,ast.FunctionDef))]
    ns={'MAX_SECONDS':20.0}
    exec(compile(tree,str(SOURCE),'exec'),ns)
    return ns


W=worker()


class Fast(W['QuietPrefixShadow']):
    """Experiment in this replay only. The generated worker patch never raises this cut."""
    def observe(self,pcm):
        super().observe(pcm)
        if self.at400 is not None:
            raise z.LIMIT['GatewayCut']('quiet400')


class Rehearsal(q.ReplayWire):
    async def sock_sendall(self,s,data):
        await super().sock_sendall(s,data)
        if len(self.sent)==1 and len(self.attempts)>1:
            self.limit=Fast(*self.sent[-1]['stop_silence_v1'])

    async def sock_recv(self,s,n):
        # Patched shadow worker has its own GatewayCut class. Z's wire simulator catches its original class.
        with patch.dict(W,GatewayCut=z.LIMIT['GatewayCut']):
            return await super().sock_recv(s,n)


class ShortDeadline(q.ReplayWire):
    async def sock_sendall(self,s,data):
        req=json.loads(data)
        q.require(req['stop_silence_v1']==[.01,400,1200] and req['completion_v1'],'wrong deadline')
        self.sent.append(req)
        self.limit=z.LIMIT['SilenceLimit'](*req['stop_silence_v1'])


async def pair(text,lookup,forced=None):
    original=await q.exercise(text,lookup,forced)
    with patch.object(q,'ReplayWire',Rehearsal):
        fast=await q.exercise(text,lookup,forced)
    return original,fast


def measured_prefix(attempt):
    packets,arrivals,_,_=attempt
    s=W['QuietPrefixShadow'](.01,640,1200)
    stop=None
    for p in packets:
        try:s.observe(np.frombuffer(p,'<i2'))
        except W['GatewayCut'] as exc:
            stop=str(exc);break
    return dict(peak=s.peak,flag=s.at400 is not None,any_strong=s.voiced,stop=stop,
                interval_ms=arrivals[2]-arrivals[1] if len(arrivals)>2 else None)


async def compare():
    rows,bank,refs,_=q.collect({});data={}
    saved=q.read(q.HERE/'baseline/results.json')['rows']
    for uid,row in rows.items():
        lookup={t:(ref,bank[ref]) for (_,t),ref in refs.items()}
        lookup.update({t:(ref,bank[ref]) for (run,t),ref in refs.items() if run==row['run']})
        a,b=await pair(row['text'],lookup)
        for k in ('status','attempt_sources','pcm_sha256','voice_ms','stall_ms','tts_text','order','sustained_ms'):
            q.require(a[k]==saved[uid]['z'][k],'baseline drift '+uid)
            if k not in ('voice_ms','sustained_ms'):
                q.require(a[k]==b[k],'replay changed '+uid+' '+k)
        rec=measured_prefix(bank[uid]);lit=saved[uid]['literal'];confirm=row['earliest_confirmation_ms']
        with patch.dict(q.CONF,TTS_RETRY_ABORT_MS='400'),patch.object(q,'ReplayWire',ShortDeadline):
            short=await q.exercise(row['text'],lookup,[row['text']])
        rec.update(short_deadline=short['status'],text=row['text'],source_sha256=row['source_sha256'],literal=lit['status'],confirm_ms=confirm,
                   would_drop_at_400=bool(lit['audio_ms'] and not short['audio_ms']),
                   original=a,experimental=b,first_gain_ms=None if a['voice_ms'] is None else a['voice_ms']-b['voice_ms'])
        data[uid]=rec
    # Same nearly silent prefix followed by a perfectly usable onset at 440 ms.
    # Verify with the actual Z candidate order and a recorded alternative, not a mock success.
    key='phraseT23/story';alt=key+'_alt';text=rows[key]['text']
    p=bank[key];late=z.attempt(b''.join(p[0][:2])+bytes(40*48)+z.tone(300))
    a,b=await pair(text,{text:('synthetic-late',late),rows[alt]['text']:(alt,bank[alt])})
    q.require(a['attempts_observed']==1 and b['attempts_observed']==2 and a['pcm_sha256']!=b['pcm_sha256'],'missing counterexample')
    return dict(rows=data,counterexample=dict(original=a,experimental=b),
                inputs={str(path.relative_to(q.ROOT)):q.sha(path.read_bytes()) for path in [SOURCE,q.GW,q.HERE/'review.py',
                        q.HERE/'baseline/results.json',q.HERE/'quiet.py',q.HERE.parent/'onset_audit/replay_za.py']+
                        [q.run_path(d)/f for d in q.SOURCES for f in ['results.json','tts.log']]},
                patch_sha256=q.sha(diff().encode()))


if __name__=='__main__':
    result=asyncio.run(compare());FOLDER.mkdir(exist_ok=True)
    PATCH.write_text(diff())
    (FOLDER/'quiet.json').write_text(json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2)+'\n')
    for k in ('flag','would_drop_at_400','first_gain_ms'):
        print(k,[(u,v[k]) for u,v in result['rows'].items() if v[k]])
