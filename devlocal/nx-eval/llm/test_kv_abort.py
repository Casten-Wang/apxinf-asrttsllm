#!/usr/bin/env python3
"""Offline CPU-only KV failure injection, using rustc and no external crates.

python3 -B llm/test_kv_abort.py
python3 -B llm/test_kv_abort.py /path/to/llm-server/src/main.rs

Optional original (unpatched) server source also exercises its actual sampling,
forward, interruption, SSE finalization and publication code with fake I/O and
model calls, both with and without overlapped forward. Input remains untouched.
"""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def new_module(patch, name):
    suffix = (HERE / patch).read_text()
    block = next(x for x in suffix.split('diff -ruN ') if x.partition('\n')[0].endswith('/' + name + '.rs'))
    return 'mod ' + name + ' {\n' + '\n'.join(line[1:] for line in block.splitlines()[4:] if line.startswith('+')) + '\n}\n'


PREFIX = r'''
#![allow(dead_code,unused,unused_assignments)]
use std::{cell::RefCell,time::Instant};
struct J;
impl std::ops::Index<&str> for J { type Output=J; fn index(&self,_:&str)->&Self {self} }
impl std::ops::IndexMut<&str> for J { fn index_mut(&mut self,_:&str)->&mut Self {self} }
impl ToString for J { fn to_string(&self)->String {"event".into()} }
macro_rules! json { ($($tt:tt)*) => {J} }
#[derive(Default)]
struct TcpStream { writes:Vec<String>, fail:usize }
fn write_sse_event(stream:&mut TcpStream, event:&str)->Result<(),()> {
    if stream.writes.len()+1==stream.fail {return Err(())}
    stream.writes.push(event.to_string());Ok(())
}
fn write_json(stream:&mut TcpStream, status:&str, _: &str)->Result<(),()> { write_sse_event(stream,status) }
struct Decoder(bool);
impl Decoder { fn decode_with_options(&self,ids:&[u32],_:bool)->Result<String,()> {
    if self.0 {Err(())} else {Ok("字".repeat(ids.len()))}
} }
struct State {kv_entry:RefCell<Option<kv_reuse::Entry<u32>>>, tokenizer:Decoder,
              eos_token_ids:Vec<u32>, tokenizer_vocab_size:usize,vocab_size:usize}
fn old(session:&str,turn:u64)->kv_reuse::Entry<u32>{kv_reuse::Entry{
    session:session.into(),turn,messages:vec![1],thinking:false,tokens:vec![7,8,9],prompt_len:2}}
fn plan(slot:&RefCell<Option<kv_reuse::Entry<u32>>>,sid:&str,turn:u64)->kv_reuse::Plan{
    kv_reuse::Request{session:Some(sid),turn:Some(turn),reset:false,messages:&[1,2,3],
        thinking:false,prompt:&[7,8,9,10]}.plan(slot.take(),true,false)
}
#[test] fn interleaved_sessions(){
    let slot=RefCell::new(None);
    for (key,n,reason) in [("A",1,"cold"),("B",1,"session"),("A",2,"session"),("B",2,"session"),("B",3,"hit")]{
        let p=plan(&slot,key,n);assert_eq!(p.reason,reason);assert!(p.save);
        slot.replace(Some(old(key,n)));
    }
    assert_eq!(plan(&slot,"B",4).cached,3);
    // Abort after the hit, without publishing either the new entry or the old one.
    assert_eq!(plan(&slot,"B",5).reason,"cold");
}
#[test] fn exhaustive_prefix_boundaries(){
    for len in [0,1,2,3,63,64,65,127,128,129,4095] {
        for diff in [0,1,2,63,64,65,127,128,129,4094,4095] {
            let mut e=old("A",1); e.tokens=vec![4;4095]; e.prompt_len=63;
            let mut prompt=vec![4;len];if diff<len{prompt[diff]=8}
            let p=kv_reuse::Request{session:Some("A"),turn:Some(2),reset:false,messages:&[1,2,3],
              thinking:false,prompt:&prompt}.plan(Some(e),true,false);
            assert_eq!(p.cached,diff.min(len.saturating_sub(1)));
            if p.cached>0{assert!(p.cached<=p.live && p.cached<len)}
        }
    }
}
'''

MODEL = r'''
struct Req{stream:bool,kv_session_id:Option<String>,kv_turn:Option<u64>,messages:Vec<u32>}
struct Model{tokens:Vec<u32>,sync:usize,fail:bool}
impl Model{
    fn forward(&mut self,id:&[u32],pos:u32)->Result<usize,&'static str>{
        assert_eq!(pos as usize,self.tokens.len()); if self.fail{return Err("forward")}
        self.tokens.extend_from_slice(id);Ok(self.tokens.len()-4)
    }
    fn backend(&mut self)->&mut Self{self}
    fn synchronize(&mut self)->Result<(),&'static str>{self.sync+=1;Ok(())}
}
struct NextTokenLogits;
impl NextTokenLogits{fn last(x:&usize,v:usize)->Result<usize,&'static str>{if v==0{Err("last")}else{Ok(*x)}}}
struct Sample{token_id:u32}
struct Sampler<'a>(&'a [u32]);
impl Sampler<'_>{fn sample(&self,i:usize)->Result<Sample,&'static str>{
    self.0.get(i).map(|&token_id|Sample{token_id}).ok_or("sampling")
}}
fn serve(state:&State,mut stream:&mut TcpStream,llm:&mut Model,ids:&[u32],sse:bool,max_new:usize){
    let plan=plan(&state.kv_entry,"A",2);assert_eq!(plan.cached,3);
    let req=Req{stream:sse,kv_session_id:Some("A".into()),kv_turn:Some(2),messages:vec![1,2,3]};
    let prompt_tokens=llm.tokens.clone();let enable_thinking=false;
    let sampler=Sampler(ids);let logits=0usize;let mut forwarded=0usize;
    let mut generated_ids=Vec::<u32>::new();let mut text=stream_text::StreamText::default();
    let mut aborted=false;let profile=false;let mut prof_first_sample_ms=0.0;let t_start=Instant::now();
    // ACTUAL LOOP
}
fn run(ids:&[u32],streaming:bool,max:usize,fail:usize,fault:&str)->(Vec<String>,Option<Vec<u32>>,usize){
    let state=State{kv_entry:RefCell::new(Some(old("A",1))),tokenizer:Decoder(fault=="decode"),
         eos_token_ids:vec![99],tokenizer_vocab_size:100,vocab_size:if fault=="last"{0}else{100}};
    let mut llm=Model{tokens:vec![7,8,9,10],sync:0,fail:fault=="forward"};
    let mut stream=TcpStream{writes:vec![],fail};serve(&state,&mut stream,&mut llm,ids,streaming,max);
    let cached=state.kv_entry.take().map(|e|e.tokens);
    if let Some(tokens)=&cached {assert_eq!(tokens,&llm.tokens)}
    (stream.writes,cached,llm.sync)
}
#[test] fn exact_rows_for_eos_limit_and_padded_vocab(){
    for (ids,n) in [(&[99][..],0),(&[42],0),(&[42,43,44],2),(&[42,43,99],2),(&[42,120],1)] {
        for stream in [true,false]{let (w,c,_)=run(ids,stream,ids.len(),0,"");
            assert_eq!(c.unwrap().len(),4+n);assert_eq!(w.last().unwrap(),if stream{"[DONE]"}else{"200 OK"});}
    }
}
#[test] fn cancel_each_write_after_hit(){
    for fail in 1..=5 {let(w,c,s)=run(&[41,42,43],true,3,fail,"");
        assert!(c.is_none());assert!(!w.iter().any(|x|x=="[DONE]"));assert_eq!(s,usize::from(fail<=3));}
    assert!(run(&[41],false,1,1,"").1.is_none());
}
#[test] fn first_and_later_errors(){
    for stream in [true,false]{for (ids,fault) in [(&[][..],""),(&[42],""),(&[42,43],"last"),(&[42,43],"decode"),(&[42,43],"forward")] {
        let(w,c,_)=run(ids,stream,2,0,fault);
        if !stream && !cfg!(fixed) && fault=="decode" {assert!(c.is_some());assert_eq!(w,["200 OK"]);continue}
        assert!(c.is_none());assert!(!w.iter().any(|x|x=="[DONE]"));
        if !stream && cfg!(fixed){assert_eq!(w,["500 Internal Server Error"])}
    }}
}
'''


def patch_block(fixed):
    # Extract the actual before and after decode statements without a checkout.
    lines = (HERE / 'kv_batch_abort.patch').read_text().split('@@')[-1].splitlines()
    block = '\n'.join(x[1:] for x in lines if x.startswith('+' if fixed else '-'))
    return '''fn batch(state:&State,mut stream:&mut TcpStream) {
        let generated_ids=vec![42u32];
    ''' + block + '''
        write_json(&mut stream,"200 OK",&text).unwrap();
        state.kv_entry.replace(Some(old("A",2)));
    }
    #[test] fn decode_error_publication(){
        for fail in [true,false]{
            let state=State{kv_entry:RefCell::new(None),tokenizer:Decoder(fail),eos_token_ids:vec![],tokenizer_vocab_size:100,vocab_size:100};
            let mut stream=TcpStream::default();batch(&state,&mut stream);
            let aborted=cfg!(fixed)&&fail;
            assert_eq!(stream.writes,[if aborted{"500 Internal Server Error"}else{"200 OK"}]);
            assert_eq!(state.kv_entry.take().is_none(),aborted);
        }
    }'''


def main():
    assert len(sys.argv) in (1, 2), __doc__
    prefix = PREFIX + new_module('kv.patch', 'kv_reuse') + new_module('stream_utf8.patch', 'stream_text')
    with tempfile.TemporaryDirectory(dir=HERE) as temp:
        work = Path(temp)
        env = dict(os.environ, TMPDIR=temp)
        src = work / 'llm-server/src/main.rs'
        if len(sys.argv) == 2:
            src.parent.mkdir(parents=True)
            src.write_bytes(Path(sys.argv[1]).read_bytes())
            for patch in ('kv.patch', 'stream_utf8.patch'):
                pieces = (HERE / patch).read_text().split('diff -ruN ')
                section = next(x for x in pieces if x.partition('\n')[0].endswith('/main.rs'))
                subprocess.run(['patch','-p1','-F','0','-f'],cwd=work,input=section[section.index('--- '):],text=True,env=env,check=True)
        for fixed in (False, True):
            program = prefix + patch_block(fixed)
            if src.exists():
                if fixed:
                    subprocess.run(['patch','-p1','-F','0','-f'],cwd=work,input=(HERE/'kv_batch_abort.patch').read_bytes(),env=env,check=True)
                s = src.read_text()
                loop = s[s.index('    let t_prof_first_sample ='):s.index('    if profile {\n        let n = decode_tokens')]
                program += MODEL.replace('// ACTUAL LOOP',loop)
            exe = work / 'test'
            flags = ['--cfg','fixed'] if fixed else []
            subprocess.run(['rustc','--edition','2021','--test',*flags,'-','-o',str(exe)],input=program,cwd=work,text=True,env=env,check=True)
            for overlap in ('0','1') if src.exists() else ('0',):
                print(f'fixed={fixed} server_decode_loop={src.exists()} overlap={overlap}',flush=True)
                subprocess.run([str(exe),'--quiet'],cwd=work,env=dict(env, APXINF_LLM_OVERLAP_NEXT_FWD=overlap),check=True)


if __name__ == '__main__': main()
