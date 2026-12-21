#!/usr/bin/env python3
"""Offline only. Compile the actual patch branches against a small CPU double."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import probe

HERE = Path(__file__).resolve().parent


RUST = r'''
#![allow(dead_code, unused_assignments)]
use std::cell::Cell;
mod apxinf_core { #[derive(Debug)] pub enum Error { Contract(&'static str), Cuda(String) } }
use apxinf_core::Error;
type Result<T> = std::result::Result<T,Error>;
struct Buffer(Vec<u8>);
impl Buffer {
    fn view(&self, offset:usize, count:usize) -> std::result::Result<Self,String> {
        Ok(Buffer(self.0[offset..offset+count].to_vec()))
    }
    fn copy_to_host(&self, to:&mut [u8]) -> std::result::Result<(),String> {
        to.copy_from_slice(&self.0); Ok(())
    }
}
mod apxinf_cuda_new {
    use super::*;
    pub struct CudaKvCache { pub keys:Vec<Buffer>, pub vals:Vec<Buffer> }
    impl CudaKvCache {
        pub fn k_buffer(&self, n:usize)->&Buffer { &self.keys[n] }
        pub fn v_buffer(&self, n:usize)->&Buffer { &self.vals[n] }
        pub fn seq_len(&self)->usize { 6 }
        pub fn as_any(&self)->&dyn std::any::Any { self }
    }
}
#[derive(Default)] struct Backend { pending:Cell<bool> }
impl Backend { fn synchronize(&self)->Result<()> { self.pending.set(false);Ok(()) } }
struct Config { head_dim:usize, num_hidden_layers:usize, num_key_value_heads:usize }
struct Snap { kv:apxinf_cuda_new::CudaKvCache, config:Config, kv_capacity:usize, backend:Backend }
impl Snap { // SNAPSHOT
}
#[test] fn snapshot_layout_and_bounds(){
    let buf=|i:u8|Buffer((i..i+32).collect());
    let mut s=Snap {kv:apxinf_cuda_new::CudaKvCache {keys:vec![buf(0),buf(64)],vals:vec![buf(32),buf(96)]},
        config:Config{head_dim:1,num_hidden_layers:2,num_key_value_heads:2},kv_capacity:8,backend:Backend::default()};
    let rows=s.kv_probe_rows(2).unwrap();
    assert_eq!(rows[0], vec![0,1,2,3,16,17,18,19,32,33,34,35,48,49,50,51]);
    assert_eq!(rows[1],rows[0].iter().map(|v|v+64).collect::<Vec<u8>>());
    s.kv.keys[0].0[4]+=1; assert_eq!(rows,s.kv_probe_rows(2).unwrap());
    s.kv.vals[1].0[19]+=1;assert_ne!(rows,s.kv_probe_rows(2).unwrap());
    assert!(s.kv_probe_rows(0).is_err() && s.kv_probe_rows(7).is_err());
}
// HASH
mod kv_reuse {
 pub struct Plan {pub cached:usize, pub live:usize,pub save:bool}
 impl Plan {pub fn miss(_:&str,save:bool)->Self {Self{cached:0,live:0,save}}}
}
struct LlmInput;
impl LlmInput {fn text(x:&[u32])->&[u32]{x}}
struct Model { rows: Vec<u32>, backend: Backend, fault:bool, prefill_len:usize, forwarded:usize }
impl Model {
 fn reset_checked(&mut self)->Result<()>{ self.rows.clear();Ok(()) }
 fn backend(&self)->&Backend{ &self.backend }
 fn prefill(&mut self,x:&[u32])->Result<usize>{assert!(self.rows.is_empty()); self.rows=x.to_vec(); self.prefill_len=x.len();Ok(x.len())}
 fn forward(&mut self,x:&[u32],pos:u32)->Result<usize>{
    assert!(!self.backend.pending.replace(true),"overwritten mapped inputs");
    assert_eq!(pos as usize,self.rows.len()); assert_eq!(x.len(),1);
    self.forwarded+=1; self.rows.extend_from_slice(x); Ok(self.rows.len())
 }
 fn resume_text(&mut self,live:usize,cut:usize,tail:&[u32])->Result<Option<usize>>{
    assert_eq!(self.rows.len(),live);self.rows.truncate(cut);
    if self.fault {self.rows[0]=0;}
    self.rows.extend_from_slice(tail);Ok(Some(self.rows.len()))
 }
 fn kv_probe_rows(&self,cut:usize)->Result<Vec<Vec<u8>>>{
    assert!(!self.backend.pending.get());Ok(vec![self.rows[..cut].iter().map(|i|*i as u8).collect()])
 }
}
struct State {kv_hits:Cell<usize>}
fn run(arm:&str,old:usize,bad:bool)->Result<bool>{
 let mut llm=Model{rows:vec![7,8,9,10,11,12,99],backend:Backend::default(),fault:bad,prefill_len:0,forwarded:0};
 let prompt_tokens=vec![7,8,9,10,11,12,13,14,15];
 let mut plan=kv_reuse::Plan{cached:6,live:7,save:true};let state=State{kv_hits:Cell::new(0)};
 let previous_prompt=old;let probe=Some(arm);let mut probe_data=None;
 let got=(|| -> Result<usize>{
 // BRANCH
 panic!()
 })()?;
 assert_eq!(got,prompt_tokens.len());assert!(!plan.save);
 let (tag,cut,prev,hashes,intact)=probe_data.unwrap();
 assert_eq!(tag,arm);assert_eq!(prev,old);assert_eq!(hashes.len(),1);
 assert_eq!(cut,if arm=="prompt"{old}else{6});
 if !bad {assert_eq!(llm.rows,prompt_tokens);}
 let real=arm=="live"||arm=="prompt";
 assert_eq!(state.kv_hits.get(),usize::from(real));assert_eq!(plan.cached,if real{cut}else{0});
 assert_eq!(llm.prefill_len,match arm{"full"|"refill"=>9,"split"=>6,"decode"=>old,_=>0});
 assert_eq!(llm.forwarded,if arm=="decode"{6-old}else{0});Ok(intact)
}
#[test] fn controls_and_prefix_corruption(){
 for arm in ["full","refill","split","decode","live","prompt"] {
    for old in [2,6]{assert!(run(arm,old,false).unwrap());assert_eq!(run(arm,old,true).unwrap(),arm=="full");}
    for old in [0,7]{assert!(run(arm,old,false).is_err());}
 }
}
'''


def rust():
    patch = (HERE / 'kv_probe.patch').read_text()
    additions = '\n'.join(x[1:] for x in patch.splitlines() if x.startswith('+') and not x.startswith('+++'))
    code = RUST.replace('// SNAPSHOT', additions[additions.index('    fn kv_probe_rows(&self, keep:'):])
    code = code.replace('// HASH', additions[additions.index('fn kv_layer_hashes'):additions.index('    let probe =')])
    code = code.replace('// BRANCH', additions[additions.index('        if let Some(arm)'):additions.index('                "kv_probe":')])
    with tempfile.TemporaryDirectory(dir=HERE) as d:
        tmp = Path(d)
        env = dict(os.environ, TMPDIR=d)
        (tmp / 'cpu.rs').write_text(code)
        subprocess.run(['rustc', '--edition', '2021', '--test', 'cpu.rs', '-o', 'test_cpu'], cwd=d, env=env, check=True)
        subprocess.run([str(tmp / 'test_cpu')], cwd=d, env=env, check=True)


def client(src):
    cases = list(probe.witnesses(src))
    assert [(f['cut'], f['decode_rows'], f['historical_first_id_diff']) for f, _, _ in cases] == [
        (43, 0, None), (74, 12, 4), (122, 23, 1), (199, 23, 1)]
    pending = {}
    def fake(_, body):
        sid = body['kv_session_id']
        if body['kv_reset']:
            facts, prev, cur = next(c for c in cases if c[1]['body']['messages'] == body['messages'])
            pending[sid] = facts, cur
            return prev['a']
        facts, cur = pending.pop(sid)
        assert body['messages'] == cur['body']['messages']
        arm = body['kv_probe']
        mixed = arm in ('live', 'decode') and facts['decode_rows']
        v = deepcopy(cur['b' if mixed else 'a'])
        hit = arm in ('live', 'prompt')
        old = facts['previous_prompt']
        cut = old if arm == 'prompt' else facts['cut']
        hashes = ['0'*16]*42
        if mixed:
            hashes[2] = 'f'*16
        v['usage'].update(kv_probe=[arm, cut, old, hashes, arm != 'refill'], kv_hit=hit,
                          kv_cached_tokens=cut if hit else 0)
        return v
    results = list(probe.run(src, None, send=fake))
    assert not pending and len(results) == 4
    for item in results:
        s = item['summary']
        assert s['overwritten_prefix'] == ['refill']
        c = s['comparisons']
        assert c['live/decode']['exact'] and c['full/refill']['exact']
        assert c['split/decode']['first_layer_diff_1based'] == (3 if s['decode_rows'] else None)
        assert c['full/live']['first_id_diff'] == s['historical_first_id_diff']
    print('offline client passed 4 cases × 6 arms, with synthetic layer and corruption flags')


if __name__ == '__main__':
    rust()
    client(json.loads(Path(sys.argv[1]).read_text()))
