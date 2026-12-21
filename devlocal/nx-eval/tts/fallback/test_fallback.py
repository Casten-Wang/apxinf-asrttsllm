"""Local-only. Real Unix socket pairs, W streaming code, stub native runner.

No application imports, TCP, Cargo, device, network or model. Replay reads 3 x
24 existing PCMs and simulates the alternate waveform. It measures eligibility
only, never efficacy or perceptual quality of an untested native build.
"""
import ast
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

import generate as g

FLAG = 'TTS_ONSET_FALLBACK_V1'
BASE = {FLAG:'1', 'TTS_STOP_SILENCE':'1', 'TTS_COMPLETION_V1':'1', 'TTS_ROBUST_STREAM':'1',
        'APXINF_TTS_ZH_ONSET':'0', 'TTS_TRIM_THRESHOLD':'0.010', 'TTS_RETRY_ABORT_MS':'900',
        'TTS_ROBUST_STALL_MS':'1200', 'TTS_TAIL_ABORT_MS':'600', 'TTS_TRIM_PREROLL_MS':'30'}
TEXT = '苹果可以当零食。'
ALT = '苹果可以当零食！'
Q = np.full(21600, .0007, dtype=np.float32)
A = np.full(4800, .3, dtype=np.float32)
B = np.full(4800, -.25, dtype=np.float32)


def pcm(arr):
    return (arr * 32767).astype('<i2').tobytes()


def worker(legacy=False):
    env = {'__name__': 'offline', 'print': lambda *a, **kw: None}
    source = (g.W/g.WORKER).read_text()
    exec(compile(source if legacy else g.worker(source), g.WORKER, 'exec'), env)
    return SimpleNamespace(**env)


GW = g.gateway((g.W/g.GW).read_text())
TREE = ast.parse(GW)
ROBUST = next(n for n in ast.walk(TREE) if getattr(n,'name',None)=='_tts_stream_clause_robust')
ORIGINAL = next(n for n in ast.walk(ast.parse((g.W/g.GW).read_text())) if getattr(n,'name',None)==ROBUST.name)
GUARDS = {node.targets[0].value.id: node.value for node in ast.walk(TREE) if isinstance(node,ast.Assign)
          and isinstance(node.targets[0],ast.Subscript) and isinstance(node.value,ast.Lambda)
          and '_onset_current' in ast.unparse(node.targets[0])}


class Runner:
    supports_onset_retry_v1 = True
    def __init__(self, scripts):
        self.scripts = list(scripts)
        self.calls = []

    def speak_stream(self, text, sink, *, max_seconds, **kwargs):
        self.calls.append((text, kwargs.copy(), max_seconds, os.environ['APXINF_TTS_ZH_ONSET']))
        complete = True
        for chunk in self.scripts.pop(0):
            if isinstance(chunk, Exception):
                raise chunk
            if chunk is None:
                complete = False
            else:
                sink(chunk)
        return {'complete': complete}


class Wire:
    AF_INET, SOCK_STREAM = socket.AF_INET, socket.SOCK_STREAM
    IPPROTO_TCP, TCP_NODELAY, SHUT_RDWR = socket.IPPROTO_TCP, socket.TCP_NODELAY, socket.SHUT_RDWR

    def __init__(self, runner, *, legacy=False, reuse=True, fragment=False, offer=None):
        self.loop = asyncio.get_running_loop()
        self.runner, self.worker = runner, worker(legacy)
        self.jobs, self.sent, self.responses = [], [], []
        self.fragment, self.on_offer = fragment, offer
        self.inflight = 0
        self.writer = self.worker.PcmWriter() if reuse else None

    def socket(self, *args):
        client, server = socket.socketpair()
        server.settimeout(2)
        self.jobs.append(self.loop.run_in_executor(None, self.serve, server))
        return client

    def serve(self, conn):
        with conn:
            try:
                trailer = self.worker.serve_one(self.runner, conn, self.writer)
                self.responses.append((trailer, conn.gettimeout()))
                conn.sendall(bytes(4) + trailer)
            except (BrokenPipeError, ConnectionResetError):
                pass

    async def sock_connect(self, sock, addr):
        pass  # socketpair endpoints are already connected

    async def sock_sendall(self, sock, data):
        self.sent.append(json.loads(data))
        await self.loop.sock_sendall(sock, data)

    async def sock_recv(self, sock, size):
        # Fragment across both sample windows and the handshake boundary.
        if self.fragment:
            size = min(size, 1 if size <= 4 else 1597)
        chunk = await self.loop.sock_recv(sock, size)
        if self.on_offer and b'Q1NS' in chunk:
            action, self.on_offer = self.on_offer, None
            return action(chunk)
        return chunk

    async def run(self, *, idx=0, alive=lambda: True, candidates=(TEXT, ALT), sr=24000, skip_guard=False, original=False):
        env = dict(os=os, socket=self, time=time, np=np, struct=struct, json=json,
                   print=lambda *a, **kw: None, asyncio=SimpleNamespace(**{**vars(asyncio),'get_running_loop':lambda:self}))
        exec(compile('from __future__ import annotations\n' + ast.unparse(ORIGINAL if original else ROBUST), g.GW, 'exec'), env)
        def inc(): self.inflight += 1
        def dec(): self.inflight -= 1
        session = SimpleNamespace(_tts_stream_host='offline', _tts_stream_port=0, tts_stream_sr=sr, _trace=False,
                                  _tts_inc=inc, _tts_dec=dec, _tts_robust_candidates=lambda _:candidates)
        meta = {} if skip_guard else {'_onset_current': alive}
        stream = env[ROBUST.name](session, candidates[0], 3, idx, meta=meta)
        try:
            parts = [part async for part in stream]
        finally:
            await stream.aclose()
            await asyncio.gather(*self.jobs)
            if self.inflight != 0:
                raise AssertionError('leaked inflight')
        return b''.join(parts), meta


class Protocol(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        env = patch.dict(os.environ, BASE)
        env.start()
        self.addCleanup(env.stop)

    async def test_same_text_once_and_no_lead_bleed(self):
        for reuse in (False,True):
            for fragmented in (False,True):
                runner = Runner([[Q[:1301],Q[1301:]],[B],[A]])
                wire = Wire(runner,reuse=reuse,fragment=fragmented)
                data, meta = await wire.run()
                self.assertEqual(data,pcm(B))
                self.assertTrue(meta['onset_retry_v1'])
                self.assertEqual(meta['attempts'],2)
                self.assertEqual([c[:2] for c in runner.calls],[(TEXT,{}),(TEXT,{'onset_retry_v1':True})])
                self.assertEqual(runner.calls[0][2], runner.calls[1][2])
                self.assertEqual(wire.responses,[(b'Q1OK',2)])
                self.assertEqual(len(wire.sent),1)
                data, meta = await wire.run()
                self.assertEqual(data,pcm(A))
                self.assertNotIn('onset_retry_v1',meta)
                self.assertTrue(all(call[3]=='0' for call in runner.calls))
                self.assertEqual(runner.calls[-1][1],{})

    async def test_no_native_on_healthy_partial_or_empty(self):
        for script, heard in [([A],True),([A,None],True),([A,RuntimeError()],True),
                              ([A,np.zeros(28800)],True),([Q[:-120]],False),([],False),
                              ([RuntimeError()],False),([Q[:-120],None],False),
                              ([np.concatenate([Q,A])],False),([np.append(Q,.7)],False)]:
            with self.subTest(heard=heard, chunks=len(script)):
                runner = Runner([script,[B]])
                data, meta = await Wire(runner).run()
                self.assertEqual(data,pcm(A if heard else B))
                self.assertEqual(len(runner.calls),1 if heard else 2)
                self.assertTrue(all(c[1]=={} for c in runner.calls))
                if heard and len(script)>1:
                    self.assertTrue(meta['tail_cut'])

    async def test_native_again_silent_error_tail_or_cancellation(self):
        for script, heard in [([Q],False),([RuntimeError()],False),([B,None],True),
                              ([B,RuntimeError()],True),([B,np.zeros(28800)],True)]:
            runner = Runner([[Q],script,[A]])
            wire = Wire(runner)
            data, meta = await wire.run()
            self.assertEqual(data,pcm(B if heard else A))
            self.assertEqual(meta['attempts'],2 if heard else 3)
            self.assertEqual(meta['tail_cut'],heard)
            self.assertEqual([bool(c[1]) for c in runner.calls],[False,True] + ([] if heard else [False]))
            if not heard:
                self.assertEqual(runner.calls[-1][0],ALT)
                self.assertNotIn('onset_offer_v1',wire.sent[-1])

    async def test_legacy_and_guard_matrix(self):
        for env, wire_opts, opts in [({FLAG:'0'},{},{}), ({'TTS_COMPLETION_V1':'0'},{},{}),
                ({'TTS_STOP_SILENCE':'0'},{},{}), ({'TTS_TRIM_THRESHOLD':'0.02'},{},{}),
                ({'TTS_RETRY_ABORT_MS':'820'},{},{}), ({},{},{'idx':1}), ({},{},{'skip_guard':True}),
                ({},{'legacy':True},{}), ({},{},{'sr':16000})]:
            with self.subTest(env=env,wire=wire_opts,opts=opts), patch.dict(os.environ,env):
                runner = Runner([[Q],[A]])
                wire = Wire(runner,**wire_opts)
                data, meta = await wire.run(**opts)
                self.assertEqual(data,pcm(A))
                self.assertNotIn('onset_retry_v1',meta)
                self.assertEqual([c[0] for c in runner.calls],[TEXT,ALT])
                if not wire_opts:
                    self.assertNotIn('onset_offer_v1',wire.sent[0])
        runner = Runner([[Q],[A]])
        runner.supports_onset_retry_v1 = False
        data, meta = await Wire(runner).run()
        self.assertEqual(data,pcm(A))
        self.assertNotIn('onset_retry_v1',meta)

    async def test_early_marker_bad_ack_and_stale_turn(self):
        for replacement in (b'FAIL', b'Q1', b'', b'Q1NSx'):
            runner = Runner([[Q],[A]])
            wire = Wire(runner,offer=lambda c:c.replace(b'Q1NS',replacement))
            data, meta = await wire.run()
            self.assertEqual(data,pcm(A))
            self.assertNotIn('onset_retry_v1',meta)
        for kind in ('spec_clause_meta','clause_meta'):
            spec = SimpleNamespace(epoch=3,overflow=False,first_pcm_ts=None)
            session = SimpleNamespace(epoch=3,_spec_alive=lambda s: s is spec)
            env = dict(self=session,spec=spec,epoch=3,metrics={'ttfa_ms':None},stop_consumer=False)
            guard = eval(compile(ast.Expression(GUARDS[kind]),'guard','eval'),env)
            self.assertTrue(guard())
            if kind=='spec_clause_meta':
                session.epoch = 4
                self.assertFalse(guard())
                spec.onset_epoch = 4
                self.assertTrue(guard())
                spec.first_pcm_ts = 0.1
                self.assertFalse(guard())
                spec.first_pcm_ts = None
            else:
                env['metrics']['ttfa_ms'] = 1
                self.assertFalse(guard())
                env['metrics']['ttfa_ms'] = None
            def expire(chunk):
                if kind=='spec_clause_meta': session._spec_alive = lambda s: False
                else: env['stop_consumer'] = True
                return chunk
            runner = Runner([[Q],[A]])
            data, meta = await Wire(runner,offer=expire).run(alive=guard)
            self.assertEqual(data,b'')
            self.assertEqual(len(runner.calls),1)
            self.assertNotIn('onset_retry_v1',meta)

    async def test_cancel_at_marker(self):
        runner = Runner([[Q],[A]])
        task = asyncio.current_task()
        def cancel(chunk):
            task.cancel()
            return chunk
        wire = Wire(runner,offer=cancel)
        with self.assertRaises(asyncio.CancelledError):
            await wire.run()
        self.assertEqual(len(runner.calls),1)
        self.assertEqual(wire.inflight,0)

    async def test_no_cross_connection_retry(self):
        # Different connection states. Production worker accepts serially.
        left = Wire(Runner([[Q],[B]]))
        right = Wire(Runner([[A]]))
        first, second = await asyncio.gather(left.run(),right.run())
        self.assertEqual((first[0],second[0]),(pcm(B),pcm(A)))
        self.assertEqual(right.runner.calls[0][1],{})

    async def test_recorded_pcm_eligibility(self):
        for arm in ('langA','langB','langT23'):
            directory = g.ROOT / 'runs' / arm
            manifest = json.loads((directory/'results.json').read_text())
            rows = manifest['rows']
            self.assertEqual(len(rows),24)
            codes = re.findall(r'prefill code=(\d+)',(directory/'tts.log').read_text())
            self.assertEqual(len(codes),25)  # warmup then 24 serial requests
            eligible, late, passed468 = [], [], []
            for row, code in zip(rows, codes[1:]):
                key = row['key']
                data = (directory/'pcm'/f'{key}_0.pcm').read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(),row['sha256'])
                samples = np.frombuffer(data,dtype='<i2')
                self.assertEqual(sum(row['packet_samples']),len(samples))
                frames = np.split(samples.astype(np.float32)/32767,np.cumsum(row['packet_samples'])[:-1])
                self.assertEqual(b''.join(map(pcm,frames)),data)
                runner = Runner([frames,[B]])
                text = manifest['texts'][key]
                out, meta = await Wire(runner).run(candidates=(text,))
                if meta.get('onset_retry_v1'):
                    self.assertEqual(code,'468')
                    self.assertEqual(out,pcm(B))  # Stub reply only.
                    eligible.append(key)
                    if row['active_ms']:
                        late.append((key,row['lead_ms']))
                elif code=='468':
                    passed468.append(key)
                if not meta.get('onset_retry_v1'):
                    # Same PCM output as the unmodified default path, including
                    # held tails, on every non-triggered real recording.
                    with patch.dict(os.environ,{FLAG:'0'}):
                        original, _ = await Wire(Runner([frames]),legacy=True).run(candidates=(text,),original=True)
                    self.assertEqual(out,original,key)
            self.assertEqual(eligible,['retry','story','fruit','polyphone','rhetorical'])
            self.assertEqual(late,[('fruit',3900.0)])
            self.assertEqual(passed468,['confirm','joined'])
            print(arm,'eligible',eligible,'late',late,'untouched 468',passed468)


class Native(unittest.TestCase):
    def test_regenerate_and_parse(self):
        patches = g.generate()
        for name, data in patches.items():
            self.assertEqual((g.HERE/name).read_text(),data)
        with tempfile.TemporaryDirectory(dir=g.HERE) as tmp:
            root = g.stage(Path(tmp))
            g.apply(Path(tmp),patches['native.patch'])
            for path in (g.BINDING,g.TRAIT,g.RUNNER,g.MODEL):
                subprocess.run(['rustfmt','--edition','2021','--config','skip_children=true',
                                '--emit','stdout',str(root/path)],stdout=subprocess.DEVNULL,check=True)
            src = (root/g.BINDING).read_text()
            self.assertIn('*, onset_retry_v1=false',src)
            self.assertIn('onset_retry_v1,\n                ..Default::default()',src)
            self.assertIn('!collect && request.sampling.onset_retry_v1',(root/g.RUNNER).read_text())
            self.assertNotIn('set_var(',patches['native.patch'])
            self.assertNotIn('os.environ[',patches['app.patch'])

    def test_compiled_native_selector(self):
        # Compile the actual two patched prefill methods with fake tensors and
        # host transfers. This is intentionally not a CUDA or PyO3 build.
        with tempfile.TemporaryDirectory(dir=g.HERE) as tmp:
            directory = Path(tmp)
            root = g.stage(directory)
            g.apply(directory,(g.HERE/'native.patch').read_text())
            source = (root/g.MODEL).read_text()
            methods = source[source.index('    pub fn prefill_host_hidden('):source.index('    /// Prefill with the embed matrix supplied as host BF16')]
            sampling = (root/g.TRAIT).read_text().split('pub struct TtsSampling',1)[1].split('\n}',1)[0]
            harness = '''
#![allow(non_camel_case_types,dead_code)]
use std::cell::RefCell;
#[derive(Default)] pub struct TtsSampling''' + sampling + '''
}
#[derive(Debug)] pub enum Error { Other(String) }
impl std::fmt::Display for Error {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {write!(f,"{:?}",self)}
}
type Result<T> = std::result::Result<T,Error>;
#[derive(Clone,Copy)] pub struct bf16(f32);
impl bf16 {fn to_f32(&self)->f32 {self.0}}
#[derive(Clone)] struct Tensor(Vec<bf16>);
impl Tensor {fn as_bf16(&self)->Result<&[bf16]> {Ok(&self.0)}}
mod transfers {use super::*; pub(super) fn to_cpu(t:&Tensor)->Result<Tensor> {Ok(t.clone())}}
mod decoder {use super::*; pub(super) fn view_rows(t:&Tensor,_:usize,_:usize,_:usize)->Result<Tensor>{Ok(t.clone())}}
struct State {prefill_ws:Option<Workspace>}
struct Workspace {logits: Tensor,final_norm:Tensor}
const TXT_HIDDEN:usize=2;
struct Model {decode_state:RefCell<State>,code:i32}
mod model {
use super::*;
impl Model {
    fn prefill_host(&self,_:&[bf16],_:usize,_:Option<usize>)->Result<i32>{Ok(self.code)}
''' + methods + '''
}}
fn fake(code:i32)->Model {
    let mut scores=vec![bf16(-1.0);3072];
    scores[468]=bf16(8.0); scores[401]=bf16(7.0); scores[403]=bf16(7.0);
    scores[3000]=bf16(10.0); scores[67]=bf16(f32::NAN);
    Model{code,decode_state:RefCell::new(State{prefill_ws:Some(Workspace{logits:Tensor(scores),final_norm:Tensor(vec![bf16(2.0);2])})})}
}
#[test] fn sequential(){
    let m=fake(468);
    assert!(!TtsSampling::default().onset_retry_v1);
    assert_eq!(m.prefill_host_hidden(&[],1).unwrap().0,468);
    let (code,hidden)=m.prefill_host_hidden_with_onset(&[],1,true).unwrap();
    assert_eq!(code,401); assert_eq!(hidden[0].to_f32(),2.0);
    assert_eq!(m.prefill_host_hidden(&[],1).unwrap().0,468);
    for c in [0,5,467,469,2047,2048,2150,3071] {
        assert_eq!(fake(c).prefill_host_hidden_with_onset(&[],1,true).unwrap().0,c);
    }
    m.decode_state.borrow_mut().prefill_ws.as_mut().unwrap().logits.0.truncate(200);
    assert!(m.prefill_host_hidden_with_onset(&[],1,true).is_err());
    assert_eq!(m.prefill_host_hidden(&[],1).unwrap().0,468);
}
#[test] fn independent(){
    let handles:Vec<_>=(0..4).map(|i|std::thread::spawn(move||{
        let m=fake(468);
        for j in 0..100 {let on=(i+j)%2==0;
            assert_eq!(m.prefill_host_hidden_with_onset(&[],1,on).unwrap().0,if on{401}else{468});
        }
    })).collect();
    for handle in handles {handle.join().unwrap();}
}
'''
            test = directory / 'isolated.rs'
            test.write_text(harness)
            env = {**os.environ,'TMPDIR':tmp,'APXINF_TTS_ZH_ONSET':'0','APXINF_QWEN3TTS_TIMING':'0'}
            subprocess.run(['rustc','--edition=2021','--test',str(test),'-o',str(directory/'selector')],env=env,check=True)
            subprocess.run([str(directory/'selector')],env=env,check=True)

    def test_worker_rejects_conflict_or_bad_ack(self):
        server = worker()
        with patch.dict(os.environ,{FLAG:'1','APXINF_TTS_ZH_ONSET':'1'}),self.assertRaises(ValueError):
            server.main()
        class Conn:
            def __init__(self,ack):
                self.incoming = [json.dumps(dict(text=TEXT,completion_v1=True,stop_silence_v1=[.01,900,1200],
                                                 onset_offer_v1=True)).encode()+b'\n',ack]
                self.sent, self.timeout = [], 120
            def recv(self,n):
                part = self.incoming.pop(0)
                if isinstance(part,Exception): raise part
                return part
            def sendall(self,data): self.sent.append(bytes(data))
            def gettimeout(self): return self.timeout
            def settimeout(self,value): self.timeout = value
        for ack in (b'',b'N',socket.timeout(),ConnectionResetError()):
            conn = Conn(ack)
            runner = Runner([[Q],[B]])
            with patch.dict(os.environ,BASE):
                status = server.serve_one(runner,conn)
            self.assertIn(status,(b'Q1ER',b'Q1ST'))
            self.assertEqual(conn.sent[-1],b'Q1NS')
            self.assertEqual(conn.timeout,120)
            self.assertEqual(len(runner.calls),1)


if __name__ == '__main__':
    unittest.main()
