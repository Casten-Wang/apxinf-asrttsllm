'use strict';
// Node 18+, no packages or browser. Only a disposable copy under client/ is patched.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {execFileSync} = require('node:child_process');
const {createHash} = require('node:crypto');
const read = file => fs.readFileSync(path.resolve(__dirname, file), 'utf8');
const sha = x => createHash('sha256').update(x).digest('hex');
const base = read('../apps/W/web/index.html');
const patch = read('stream.patch');
const script = html => html.match(/<script>([\s\S]*?)<\/script>/)[1];
function applyPatch() {
  const tmp = fs.mkdtempSync(path.join(__dirname, '.verify-'));
  try {
    fs.mkdirSync(path.join(tmp, 'web'));
    const target = path.join(tmp, 'web/index.html');
    fs.writeFileSync(target, base);
    const log = execFileSync('patch', ['-p1', '-F0', '-d', tmp], {input: patch, encoding:'utf8'});
    assert.doesNotMatch(log, /offset|fuzz|FAILED/i);
    const result = read(target);
    assert.equal(base.replace(script(base), ''), result.replace(script(result), ''));
    return result;
  } finally { fs.rmSync(tmp, {recursive:true}); }
}
const updated = applyPatch();
const original = script(base), fixed = script(updated);
const tests = [];
const test = (name, run) => tests.push({name, run});
const near = (x,y,eps=1e-8) => assert(Math.abs(x-y)<eps, `${x} != ${y}`);
const deferred = () => {let resolve, reject; const promise = new Promise((ok,no) => {resolve=ok; reject=no;}); return {promise,resolve,reject};};
const track = () => ({stops:0, stop(){this.stops++;}, getTracks(){return [this];}});
function harness(code=fixed, rate=48000) {
  const contexts=[], sockets=[], permissions=[], events={}, el={};
  const element=()=>({textContent:'',value:'',children:[],classList:{add(){},remove(){}},appendChild(x){this.children.push(x);},click(){return this.onclick();}});
  const document={getElementById:id=>el[id]??=element(),createElement:element};
  class Socket {
    constructor(url){assert.equal(url,'wss://offline.invalid/ws/voice');this.sent=[];this.readyState=0;sockets.push(this);}
    send(data){assert.equal(this.readyState,1);this.sent.push(data);}
    close(){this.readyState=3;}
    open(){this.readyState=1;return this.onopen();}
    json(type,epoch,fields={}){this.onmessage({data:JSON.stringify({type,epoch,...fields})});}
    audio(epoch,hz=24000,n=240){this.onmessage({data:packet(epoch,hz,n)});}
    push(data){this.ctx.proc.onaudioprocess({inputBuffer:{getChannelData:()=>data}});}
  }
  class Context {
    constructor(){this.state='suspended';this.currentTime=0;this.sampleRate=rate;this.destination={};this.nodes=[];this.sources=[];contexts.push(this);}
    async resume(){this.state='running';}
    async close(){this.state='closed';}
    node(props){const node={connect(){},disconnect(){this.disconnected=true;},...props};this.nodes.push(node);return node;}
    createMediaStreamSource(s){this.mic=s;return this.node({});}
    createScriptProcessor(size,i,o){assert.deepEqual([i,o],[1,1]);return this.proc=this.node({size});}
    createGain(){return this.node({gain:{}});}
    createBuffer(ch,n,hz){assert.equal(ch,1);const data=new Float32Array(n);return {duration:n/hz,getChannelData:()=>data};}
    createBufferSource(){const s=this.node({start(t){this.when=t;},stop(){this.stopped=true;}});this.sources.push(s);return s;}
  }
  const sandbox={document, window:{AudioContext:Context,addEventListener:(type,f)=>events[type]=f},
    location:{protocol:'https:',host:'offline.invalid'}, WebSocket:Socket,
    navigator:{mediaDevices:{getUserMedia(options){assert(options.audio.echoCancellation);const p=deferred();permissions.push(p);return p.promise;}}}};
  vm.runInNewContext(code,sandbox);
  const connect=()=>{el.btnCall.click();return sockets.at(-1);};
  const begin=()=>{const w=connect();const done=w.open();w.ctx=contexts.at(-1);return {w,done,p:permissions.at(-1)};};
  const ready=async()=>{const {w,done,p}=begin();p.resolve(track());await done;w.json('ready',0);return w;};
  return {el,events,contexts,sockets,permissions,connect,begin,ready,log:()=>el.chatLog.children.map(x=>x.textContent)};
}
function packet(epoch,hz,n) {
  const out=new DataView(new ArrayBuffer(8+2*n));
  out.setUint32(0,epoch,true);out.setUint32(4,hz,true);
  if (n) out.setInt16(8,-16384,true);
  return out.buffer;
}
function tone(rate,hz,length) {
  return Float32Array.from({length},(_,i)=>0.5*Math.sin(2*Math.PI*hz*i/rate));
}
async function convert(code,rate,input,blocks) {
  const h=harness(code,rate), w=await h.ready();
  const shape=blocks||[w.ctx.proc.size];
  let i=0;
  for(let offset=0;offset<input.length;){
    const end=Math.min(offset+shape[i++%shape.length],input.length);
    w.push(input.subarray(offset,end));offset=end;
    if (code===fixed) assert.equal(w.sent.length,Math.floor(offset*16000/rate/256));
  }
  const bytes=Buffer.concat(w.sent.map(x=>Buffer.from(x)));
  h.el.btnCall.click();
  return {bytes,frames:w.sent.length,samples:bytes.length/2,block:w.ctx.proc.size,
    sizes:[...new Set(w.sent.map(x=>x.byteLength))]};
}
const report={node:process.version,sha256:{base:sha(base),patch:sha(patch),patched:sha(updated)},rates:{},tests:[],limits:[
  'Offline mocked Web Audio, DOM and WebSocket. No browser, sound device, network, speech accuracy or runtime latency measurements.',
  '16 ms describes the packet payload. ScriptProcessor runs on the main thread in 512-sample callbacks, subject to scheduling jitter. No transport backpressure policy.',
  'The causal FIR adds about 1.5 ms of group delay. An unfinished frame (0–255 samples) and filter tail are intentionally discarded on hangup or reset. Manual barge preserves capture.',
  'Values at -120 dB are the display floor for quantized PCM silence, not a measured analog noise floor. Tones have peak amplitude 0.5, first 128 output samples excluded.',
  'W has no per-request IDs. Reset relies on state:idle and text_turn has no mandatory dedicated acknowledgement. An unseen simultaneous server turn cannot always be distinguished. Missing control acknowledgements require reconnect.'
]};
test('W protocol and unchanged markup',()=>{
  const g=read('../apps/W/gateway/session_orchestrator.py');
  assert.match(read('../apps/W/gateway/app.py'),/"type": "ready", "epoch": session.epoch/);
  assert.match(read('../apps/W/gateway/turn_detector.py'),/vad_hop_size: int = 256/);
  assert.match(g,/struct.pack\("<II", int\(epoch\), int\(sample_rate\)\)/);
  assert.match(g,/if had_active:\s+await self.send_json\(\{"type": "barge_in"/);
  assert.match(g,/mtype == "reset":\s+self.epoch \+= 1[\s\S]*?_set_state\("idle"\)/);
  assert.match(g,/mtype == "barge_in":\s+self.epoch \+= 1[\s\S]*?_set_state\("listening"\)/);
  assert.match(g,/mtype == "text_turn":[\s\S]*?self.epoch \+= 1[\s\S]*?_cancel_active\("new_text_turn"\)/);
});
for (const rate of [44100,48000]) {
  const info=report.rates[rate]={};
  test(`${rate} Hz, 20.48 s whole blocks, zero cumulative sample loss`,async()=>{
    const input=tone(rate,997,rate*2048/100);
    const expected=input.length*16000/rate;
    const a=await convert(original,rate,input), b=await convert(fixed,rate,input);
    assert.equal(a.block,2048);assert.equal(input.length%a.block,0);
    assert.equal(a.samples,Math.floor(a.block*16000/rate)*input.length/a.block);
    assert.equal(expected-a.samples,rate===44100?17:320);
    assert.equal(b.block,512);assert.deepEqual(b.sizes,[512]);assert.equal(b.samples,expected);
    assert.equal(b.frames,1280);
    info.duration_s=20.48;info.expected_samples=expected;
    for(const [label,x] of [['old',a],['fixed',b]]) info[label]={callback:x.block,frames:x.frames,bytes_per_packet:x.sizes,samples:x.samples,lost:expected-x.samples};
  });
  test(`${rate} Hz, identical bytes across arbitrary partitions and continuous phase`,async()=>{
    const hz=4300, input=tone(rate,hz,rate+131);
    const a=await convert(fixed,rate,input), b=await convert(fixed,rate,input,[1,7,64,211,513,2048,13,1900]);
    assert(a.bytes.equals(b.bytes));
    let err=0;
    for(let j=128;j<a.samples;j++) {
      const expected=.5*Math.sin(2*Math.PI*hz*((j+1)/16000-(1+Math.ceil(rate*.0015))/rate));
      err+=(a.bytes.readInt16LE(2*j)/32768-expected)**2;
    }
    info.phase_rms_error=Math.sqrt(err/(a.samples-128));
    assert(info.phase_rms_error<0.0001,`${info.phase_rms_error}`);
  });
  test(`${rate} Hz, passband and alias rejection`,async()=>{
    info.gain_db={};
    for (const hz of [1000,6000,8200,9000,12000]) {
      const gains={};
      for(const [label,code] of [['old',original],['fixed',fixed]]) {
        const x=await convert(code,rate,tone(rate,hz,rate));
        let energy=0;
        for(let i=128;i<x.samples;i++) energy+=(x.bytes.readInt16LE(i*2)/32768)**2;
        const rms=Math.sqrt(energy/(x.samples-128));
        gains[label]=Number((20*Math.log10(Math.max(1e-6,rms*Math.sqrt(8)))).toFixed(2));
      }
      assert(Math.abs(gains.old)<.1);
      if (hz<=6000) assert(Math.abs(gains.fixed)<.1,JSON.stringify(gains));
      else assert(gains.fixed<=-50,JSON.stringify(gains));
      info.gain_db[hz]=gains;
    }
  });
}
test('s16le saturation, tail retained across callbacks, discarded only on hangup',async()=>{
  const h=harness(),w=await h.ready();
  w.push(new Float32Array(767).fill(1.1));assert.equal(w.sent.length,0);
  w.push(Float32Array.of(1.1));assert.equal(new DataView(w.sent[0]).getInt16(510,true),32767);
  w.push(new Float32Array(900).fill(-1.1));assert.equal(new DataView(w.sent[1]).getInt16(510,true),-32768);
  h.el.btnCall.click();const next=await h.ready();next.push(new Float32Array(767));assert.equal(next.sent.length,0);
  next.push(Float32Array.of(0));assert(Buffer.from(next.sent[0]).every(x=>x===0));
});
test('20 ms first and post-gap delay, contiguous and exactly-on-time packets',async()=>{
  const h=harness(),w=await h.ready(),ctx=w.ctx;
  w.json('state',1,{state:'speaking'});w.audio(1);w.audio(1,48000,480);
  const [first,second]=ctx.sources;
  near(first.when,.02);near(second.when,.03);near(first.buffer.getChannelData(0)[0],-.5);
  ctx.currentTime=second.when+second.buffer.duration;w.audio(1);near(ctx.sources[2].when,.04);
  ctx.currentTime=.1;w.audio(1);near(ctx.sources[3].when,.12);
  first.onended();w.json('state',1,{state:'idle'});assert(!second.stopped);
  w.json('barge_in',2,{reason:'speech_barge_in'});assert(second.stopped && second.disconnected);assert(!first.stopped);
  w.json('state',3,{state:'thinking'});w.audio(3);near(ctx.sources.at(-1).when,.12);
});
test('old epoch cannot affect text, state, metrics, errors or queued PCM',async()=>{
  const h=harness(),w=await h.ready();
  w.json('asr_final',4,{text:'旧问题'});w.json('llm_delta',4,{delta:'旧回复'});w.audio(4);
  w.json('asr_final',5,{text:'新问题'});assert(w.ctx.sources[0].stopped);
  w.json('state',5,{state:'speaking'});w.json('metrics',5,{ttfa_ms:10});w.audio(5);
  for(const type of ['barge_in','asr_final','llm_delta','metrics','error','state'])
    w.json(type,4,{text:'旧',delta:'旧',state:'idle',ttfa_ms:90,message:'旧'});
  w.audio(4);w.audio(6);w.json('llm_delta',5,{delta:'新回复'});
  assert.deepEqual(h.log(),['旧问题','旧回复','新问题','新回复']);
  assert.equal(h.el.statePill.textContent,'speaking');assert.equal(h.el.mTtfa.textContent,10);
  assert.equal(w.ctx.sources.length,2);assert(!w.ctx.sources.at(-1).stopped);
});
test('local barge blocks queued messages, even unseen voice turn, until manual listening',async()=>{
  const h=harness(),w=await h.ready();w.json('llm_delta',3,{delta:'开始'});w.audio(3);
  h.el.btnBarge.click();assert(w.ctx.sources[0].stopped);
  assert.deepEqual(JSON.parse(w.sent[0]),{type:'barge_in'});
  w.json('llm_delta',3,{delta:'迟到'});w.audio(3);w.json('state',4,{state:'listening',vad_prob:.91});
  w.json('asr_final',5,{text:'已排队'});w.json('llm_delta',5,{delta:'已排队'});w.audio(5);
  w.json('barge_in',6,{reason:'client_barge_in'});w.audio(6);
  assert.deepEqual(h.log(),['开始']);assert.equal(w.ctx.sources.length,1);
  w.json('state',6,{state:'listening'});assert.equal(h.el.statePill.textContent,'listening');
  w.json('llm_delta',6,{delta:'错误控制轮'});w.audio(6);
  w.json('asr_final',7,{text:'继续'});w.json('llm_delta',7,{delta:'好的'});w.audio(7);
  assert.deepEqual(h.log(),['开始','继续','好的']);assert.equal(w.ctx.sources.length,2);
});
test('barge/reset without active task, successive controls and a text-only turn',async()=>{
  const h=harness(),w=await h.ready();
  h.el.btnBarge.click();h.el.btnReset.click();h.el.txtInput.value=' 一句话 ';h.el.btnSend.click();
  assert.deepEqual(w.sent.map(x=>JSON.parse(x)),[{type:'barge_in'},{type:'reset'},{type:'text_turn',text:'一句话'}]);
  w.json('state',2,{state:'listening'});w.json('llm_delta',2,{delta:'旧'});w.audio(2);
  w.json('state',3,{state:'idle'});w.json('llm_delta',3,{delta:'旧'});w.audio(3);
  w.json('llm_delta',4,{delta:'回答'});w.audio(4);
  assert.deepEqual(h.log(),['对话上下文已清空','一句话','回答']);assert.equal(w.ctx.sources.length,1);
  h.el.btnReset.click();w.json('llm_delta',4,{delta:'过期'});w.audio(4);
  w.json('state',5,{state:'idle'});w.json('asr_final',6,{text:'新话题'});w.audio(6);
  assert.equal(w.ctx.sources.length,2);assert.equal(h.log()[2],'回答');
});
test('same epoch after new_text_turn/new_turn cancellation remains valid',async()=>{
  const h=harness(),w=await h.ready();
  w.json('llm_delta',1,{delta:'一'});w.audio(1);
  h.el.txtInput.value='二';h.el.btnSend.click();assert(w.ctx.sources[0].stopped);
  w.json('llm_delta',1,{delta:'旧'});w.audio(1);
  w.json('barge_in',2,{reason:'new_text_turn'});w.json('llm_delta',2,{delta:'三'});w.audio(2);
  w.json('barge_in',3,{reason:'new_turn'});w.json('asr_final',3,{text:'四'});w.json('llm_delta',3,{delta:'五'});w.audio(3);
  assert.deepEqual(h.log(),['一','二','三','四','五']);assert.equal(w.ctx.sources.length,3);
});
test('stale close, error, message, track, audio callbacks and old playhead isolated',async()=>{
  const h=harness(),w=await h.ready();w.ctx.currentTime=99;w.json('llm_delta',99,{delta:'过去'});w.audio(99);
  const callbacks=[w.onclose,w.onerror,w.ctx.mic.onended,w.ctx.sources[0].onended];
  const send=w.onmessage, push=w.ctx.proc.onaudioprocess;
  h.el.btnCall.click();assert.equal(w.ctx.state,'closed');assert.equal(w.ctx.mic.stops,1);assert(w.ctx.nodes.every(n=>n.disconnected));
  const next=await h.ready();next.json('llm_delta',1,{delta:'现在'});next.audio(1);
  callbacks.forEach(cb=>cb());send({data:packet(99,24000,100)});send({data:JSON.stringify({type:'llm_delta',epoch:99,delta:'旧'})});
  push({inputBuffer:{getChannelData:()=>new Float32Array(2048)}});
  assert.equal(next.readyState,1);assert.equal(next.sent.length,0);assert.deepEqual(h.log(),['过去','现在']);
  assert.equal(next.ctx.sources.length,1);near(next.ctx.sources[0].when,.02);
  next.ctx.mic.onended();assert.equal(next.readyState,3);assert.equal(next.ctx.state,'closed');
});
test('late getUserMedia resolution and rejection cannot capture or stop the new call',async()=>{
  const h=harness();const a=h.begin();h.el.btnCall.click();const b=h.begin();b.w.onclose();
  const next=await h.ready(),old=track();a.p.resolve(old);b.p.reject(new Error('denied'));
  await Promise.all([a.done,b.done]);assert.equal(old.stops,1);assert.deepEqual(h.log(),[]);
  assert.equal(next.readyState,1);assert.equal(next.ctx.mic.stops,0);assert.equal(next.ctx.state,'running');
  h.events.pagehide();assert.equal(next.ctx.mic.stops,1);assert.equal(next.readyState,3);
});
test('cancel while connecting, failed permission and socket error release resources',async()=>{
  const h=harness(),old=h.connect(),lateOpen=old.onopen;h.el.btnCall.click();
  const {w,p,done}=h.begin();await lateOpen();assert.equal(h.permissions.length,1);
  p.reject(new Error('denied'));await done;assert.equal(w.readyState,3);assert.equal(w.ctx.state,'closed');
  assert.match(h.log()[0],/denied/);const next=await h.ready();next.onerror();assert.equal(next.ctx.mic.stops,1);
});
test('reset discards pre-reset audio tail while manual barge retains capture',async()=>{
  const h=harness(),w=await h.ready();
  w.push(new Float32Array(767).fill(.5));assert.equal(w.sent.length,0);
  h.el.btnReset.click();w.push(new Float32Array(767));assert.equal(w.sent.length,1);
  w.push(new Float32Array(1));assert.equal(w.sent.length,2);assert(Buffer.from(w.sent[1]).every(x=>x===0));
  w.json('state',1,{state:'idle'});w.push(new Float32Array(767).fill(.5));
  h.el.btnBarge.click();w.push(Float32Array.of(.5));assert.equal(w.sent.length,4);
  assert.equal(new DataView(w.sent[3]).getInt16(510,true),16384);
});
test('legacy leak reproduction versus corrected client',async()=>{
  report.lifecycle={};
  for (const [label,code] of [['old',original],['fixed',fixed]]) {
    const h=harness(code),w=await h.ready();w.json('llm_delta',9,{delta:'旧'});w.audio(9);
    h.el.btnBarge.click();w.json('llm_delta',9,{delta:'穿透'});w.audio(9);
    const textLeak=h.log().join('').includes('穿透');
    const pcmLeak=w.ctx.sources.length>1;
    const delayed=w.onclose;h.el.btnCall.click();const n=await h.ready();
    n.json('state',1,{state:'speaking'});n.audio(1);const suppressedNewCall=n.ctx.sources.length===0;
    delayed();const staleCloseKilledNewCall=n.readyState===3;
    const result={textLeak,pcmLeak,suppressedNewCall,staleCloseKilledNewCall};
    assert(Object.values(result).every(b=>b===(label==='old')),JSON.stringify(result));
    report.lifecycle[label]=result;
  }
});
test('malformed or unversioned input ignored',async()=>{
  const h=harness(),w=await h.ready();w.json('state',1,{state:'idle'});
  for (const data of ['{','null',new ArrayBuffer(7),new ArrayBuffer(9),packet(1,0,10),packet(1,24000,0)]) w.onmessage({data});
  for (const epoch of [undefined,null,-1,4.1,'3',1e10]) w.json('llm_delta',epoch,{delta:'坏'});
  w.audio(1);assert.equal(w.ctx.sources.length,1);assert.deepEqual(h.log(),[]);
});
(async()=>{
  for (const {name,run} of tests) {
    try {await run();report.tests.push(name);}
    catch (err) {console.error(name);throw err;}
  }
  assert.equal(sha(read('../apps/W/web/index.html')),report.sha256.base);
  report.passed=report.tests.length;
  console.log(JSON.stringify(report,null,2));
})().catch(err=>{console.error(err);process.exitCode=1;});
