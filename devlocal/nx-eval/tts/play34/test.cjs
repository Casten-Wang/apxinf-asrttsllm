// Exercise the actual original and patched Web Audio scheduler in memory only.
const fs = require('node:fs');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const read = name => fs.readFileSync(__dirname + '/' + name, 'utf8');
const src = read('../../apps/Edge28/web/index.html');
const hunk = read('short.patch').trimEnd().split('\n').slice(3);
function part(sign) {
  return hunk.filter(line => [' ', sign].includes(line[0])).map(line => line.slice(1)).join('\n');
}
assert.equal(src.split(part('-')).length, 2);
function load(html) {
  const code = html.slice(html.indexOf('function stopPlayback('), html.indexOf('function control('));
  return vm.runInNewContext(code+'\n({enqueuePcm,stopPlayback})');
}
const base = load(src), candidate = load(src.replace(part('-'), part('+')));
function state(epoch, enabled) {
  return {epoch, floor:0, silentEpoch:-1, pending:[], sources:new Set(), starts:[],
    head:null, shortRefill:enabled, ctx:{currentTime:0,
      createBuffer(channels, n, hz) {
        const data = new Float32Array(n);
        return {duration:n/hz, getChannelData:() => data};
      },
      createBufferSource() {
        return {connect(){}, start(t){this.at=t;}, stop(){this.stopped=true;}, disconnect(){this.gone=true;}};
      }
    }};
}
function feed(api, c, ms, bytes, epoch=c.epoch, rate=24000) {
  const a = new DataView(new ArrayBuffer(8+bytes));
  a.setUint32(0,epoch,true);
  a.setUint32(4,rate,true);
  a.setInt16(8,-32768,true);
  a.setInt16(6+bytes,32767,true);
  c.ctx.currentTime = ms/1000;
  const n = c.sources.size;
  api.enqueuePcm(c, a.buffer);
  if (n === c.sources.size) return null;
  const source = [...c.sources].at(-1), data = source.buffer.getChannelData(0);
  assert.equal(data.length,bytes/2);
  assert.equal(data[0],-1);
  assert.equal(data.at(-1),32767/32768);
  return source.at*1000;
}
function close(a,b) { assert.ok(Math.abs(a-b)<1e-6, `${a} vs ${b}`); }
const c = state(4,true);
close(feed(candidate,c,0,75*48),20);  // first packet
close(feed(candidate,c,50,40*48),95); // nonempty queue
close(feed(candidate,c,200,75*48),305);
close(feed(candidate,c,362,240*48),380);
assert.equal(feed(candidate,c,400,75*48,3),null);
c.pending.push(1);
assert.equal(feed(candidate,c,500,75*48),null);
c.pending.pop();
const pending = [...c.sources];
candidate.stopPlayback(c);
assert.ok(pending.every(s => s.stopped && s.gone && s.onended===null));
assert.equal(c.sources.size,0);
assert.equal(c.head,null);
close(feed(candidate,c,600,75*48),620);
close(feed(candidate,c,2000,75*48),2020); // long stall
close(feed(candidate,c,2150,120*48),2170); // longer packet
close(feed(candidate,c,2300,75*32,4,16000),2320); // different sample rate
// Counterexamples: a coalesced next packet adds needless delay, too late still stalls.
for (const dt of [1,162,190]) {
  const a=state(1,true);
  close(feed(candidate,a,0,240*48),20);
  close(feed(candidate,a,340,75*48),445);
  close(feed(candidate,a,340+dt,240*48),dt>180 ? 360+dt : 520);
}
const cases = JSON.parse(fs.readFileSync(0,'utf8') || '[]');
let packets = 0;
for (const test of cases) {
  for (const [api,flag,key] of [[base,undefined,'base'],[candidate,undefined,'base'],[candidate,true,'short']]) {
    const s=state(test.trace[0][1],flag);
    test.trace.forEach(([ms,e,n],idx) => close(feed(api,s,ms,n,e),test[key][idx]));
  }
  packets += test.trace.length;
}
console.log('Node mocked scheduler checks OK',cases.length,'turns',packets,'packets per arm');
