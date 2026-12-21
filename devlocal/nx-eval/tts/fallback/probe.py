"""W23 24-clause diagnostic. Times are gateway emissions, before WS/edge playout."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sys
import time
from stage_pair import FLAG, GW, WORKER, NX, guarded, read, require, sha, tag, validate_build


async def capture(session, texts, measure, out):
    (out/'pcm').mkdir()
    rows, issues = [], []
    for epoch, (key,text) in enumerate(texts.items(),1):
        session.epoch = epoch
        meta, packets, arrivals = {}, [], []
        if os.environ[FLAG]=='1':
            meta['_onset_current'] = lambda: session.epoch==epoch and not packets
        start = time.perf_counter()
        async for chunk in session._tts_stream_clause(text,epoch,0,meta=meta):
            arrivals.append((time.perf_counter()-start)*1000)
            packets.append(bytes(chunk))
        total = (time.perf_counter()-start)*1000
        require(session._tts_inflight==0 and meta.get('candidates') and '_onset_current' not in meta, 'incomplete gateway telemetry')
        pcm = b''.join(packets)
        if pcm:
            r = measure(packets,arrivals,total)
        else:
            r = dict(first_ms=None,active_packet_ms=None,lead_ms=None,active_ms=0,total_ms=total,rtf=None,
                     audio_ms=0,samples=0,max_gap_ms=None,stall_ms=None,trim_stall_ms=None,clip_fraction=None,
                     rms=None,sha256=hashlib.sha256(pcm).hexdigest(),arrivals_ms=[],packet_samples=[])
        (out/'pcm'/(key+'_0.pcm')).write_bytes(pcm)
        for problem in ['failed','tail_cut']:
            if meta.get(problem): issues.append([key,problem])
        if r['active_ms']<100 or (r['clip_fraction'] or 0)>.001: issues.append([key,'audio'])
        rows.append(dict(key=key,round=0,gateway=meta,**r))
        print(key,meta,r['active_ms'],r['total_ms'],flush=True)
        tmp = out/'results.partial'
        tmp.write_text(json.dumps(dict(texts=texts,rounds=1,rows=rows,issues=issues,scope='gateway_clause'),ensure_ascii=False,allow_nan=False))
        tmp.replace(out/'results.json')
    return rows


async def main():
    name, source, suffix, payload, digest = sys.argv[1:]
    tag(name); tag(source)
    require(suffix in ('Off','On'),'bad arm')
    arm = name+suffix
    out = guarded('tts',arm,arm,payload)
    record = validate_build(NX,source,digest)
    setup = NX/'runs'/(name+('Build' if source==name else 'Prep'))
    pair = read(setup/'pair.json')
    app = NX/'apps'/name
    require(pair['build']==record and read(out/'invocation.json')['app']==str(app),'wrong build or app')
    require(all(sha(app/p)==pair['app'][p] for p in (GW,WORKER)), 'changed app')
    require(all(os.environ[k]==v for k,v in read(setup/(arm+'.json')).items()), 'different arm environment')
    require(os.environ[FLAG]==str(int(suffix=='On')) and os.environ['APXINF_TTS_ZH_ONSET']=='0','wrong gates')
    require(os.environ['TTS_RETRY_ABORT_MS']=='640' and os.environ['TTS_STREAM_SR']=='24000','wrong W23 threshold')
    sys.path[:0] = [str(app/'gateway'),str(NX/'tts')]
    from session_orchestrator import VoiceSession
    from mandarin import texts
    from tts_probe import measure
    require(len(texts)==24,'wrong corpus')
    session = VoiceSession.__new__(VoiceSession)
    session._tts_stream_host,session._tts_stream_port = '127.0.0.1',18404
    session.tts_stream_sr,session._trace = 24000,False
    session._tts_inflight,session._tts_idle = 0,asyncio.Event()
    session._tts_idle.set()
    await capture(session,texts,measure,out)


if __name__=='__main__':
    asyncio.run(main())
