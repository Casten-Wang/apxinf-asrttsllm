"""Measure the actual per-clause gateway method, without a websocket or LLM.

A/B/new share the same text and timing boundary. The independent heldout.py
worker test always remains retry-free. This measurement allows gateway retries.
"""
import argparse, asyncio, hashlib, inspect, json, os, sys, time
from pathlib import Path
from mandarin import texts as dev
from heldout import frozen, mapping
from tts_probe import measure


def corpus(mode):
    if mode == 'dev':
        return dev, dev
    data = frozen()
    return mapping(data, 'text'), mapping(data, 'spoken')


async def run(session, out, mode):
    texts, refs = corpus(mode)
    out.joinpath('pcm').mkdir()
    out.joinpath('references.json').write_text(json.dumps(refs,ensure_ascii=False))
    result = dict(scope='gateway_clause', mode=mode, texts=texts, rounds=1, rows=[], issues=[])
    method = session._tts_stream_clause
    metadata = 'meta' in inspect.signature(method).parameters
    for n, (key, text) in enumerate(texts.items(), 1):
        session.epoch = n
        meta, packets, arrivals = {}, [], []
        start = time.perf_counter()
        stream = method(text, n, 0, **({'meta':meta} if metadata else {}))
        try:
            async for packet in stream:
                arrivals.append((time.perf_counter()-start)*1000)
                packets.append(bytes(packet))
        except (ValueError, OSError, EOFError, RuntimeError) as err:
            result['issues'].append([key,repr(err)])
            meta['transport_error'] = repr(err)
        finally:
            await stream.aclose()
        total = (time.perf_counter()-start)*1000
        assert session._tts_inflight == 0
        pcm = b''.join(packets)
        assert all(p and len(p)%2 == 0 for p in packets)
        if pcm:
            r = measure(packets, arrivals, total)
        else:
            r = dict(first_ms=None,active_packet_ms=None,lead_ms=None,active_ms=0,total_ms=total,
                     audio_ms=0,samples=0,rtf=None,max_gap_ms=None,stall_ms=None,trim_stall_ms=None,
                     rms=None,clip_fraction=None,sha256=hashlib.sha256(pcm).hexdigest(),arrivals_ms=[],packet_samples=[])
        assert r['sha256']==hashlib.sha256(pcm).hexdigest()
        (out/'pcm'/(key+'_0.pcm')).write_bytes(pcm)
        if r['active_ms']<100 or meta.get('tail_cut') or meta.get('failed'):
            result['issues'].append([key,'incomplete_or_short'])
        result['rows'].append(dict(key=key,round=0,gateway=meta,metadata=metadata,**r))
        tmp = out/'results.partial'
        tmp.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False))
        tmp.replace(out/'results.json')
        print(key,meta.get('attempts'),r['active_ms'],round(total),flush=True)
    return result


async def main(mode):
    out = Path(os.environ['RUN_DIR'])
    inv = json.loads((out/'invocation.json').read_text())
    assert inv['parts']=='tts' and os.environ['TTS_STREAM_ADDR']=='127.0.0.1:18404'
    app = Path(inv['app'])/'gateway'
    assert hashlib.sha256((app/'session_orchestrator.py').read_bytes()).hexdigest()==json.loads((out/'sha.json').read_text())[str(app/'session_orchestrator.py')]
    sys.path.insert(0,str(app))
    from session_orchestrator import VoiceSession
    session = VoiceSession.__new__(VoiceSession)
    session._tts_stream_host,session._tts_stream_port='127.0.0.1',18404
    session.tts_stream_sr,session._trace=24000,False
    session._tts_inflight,session._tts_idle=0,asyncio.Event()
    session._tts_idle.set()
    await run(session,out,mode)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['dev','holdout'])
    asyncio.run(main(parser.parse_args().mode))
