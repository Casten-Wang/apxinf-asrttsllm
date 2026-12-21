"""Attribute logged native times to post-ready TTS requests, including explicit retry outcomes."""
import json,re,sys,statistics,hashlib,collections
from pathlib import Path as P

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def collect(label,manifest,proof):
    root=P('runs',label)
    for name in ['tts.log','results.json']:
        p=root/name;assert sha(p)==manifest[str(p)];proof[str(p)]=sha(p)
    raw=json.loads((root/'results.json').read_bytes());warm,log=(root/'tts.log').read_text().split('listening on 127.0.0.1:18404');graphs=re.findall(r'codec graph (\d+) frames captured: \d+ nodes, workspace (\d+)/(\d+) bytes',warm)
    events=[]
    for s in log.splitlines():
        if s.startswith('[qwen3-tts] frame0 codes:'):events.append('start')
        if s.startswith('[qwen3-tts] prompt='):events.append({k:float(v) for k,v in re.findall(r'(\w+)=([0-9.]+)',s)})
        if s.startswith('[q3tts] gateway stop=no-onset'):events.append('no-onset')
        if s.startswith('[q3tts] request failed: BrokenPipeError'):events.append('broken-pipe')
        if s.startswith('[q3tts] text='):events.append(re.fullmatch(r"\[q3tts\] text='(.*?)' chunks=\d+ .*?complete=(True|False)",s).groups())
    q=collections.deque(events);stats=[]
    for key,r in zip(raw['texts'],raw['rows']):
        assert key==r['key'];gw=r.get('gateway',{});text=gw.get('tts_text',raw['texts'][key]);aborts=[]
        for _ in range(gw.get('attempts',1)-1):
            assert q.popleft()=='start';reason=q.popleft();assert reason in ('no-onset','broken-pipe');aborts.append(reason)
        assert q.popleft()=='start';m=q.popleft();prefix,done=q.popleft();assert prefix and text.startswith(prefix) and isinstance(m,dict)
        assert m['frames']*1920>=r['samples'] and (gw or m['frames']*1920==r['samples'])
        stats.append(dict(key=key,text=text,aborts=aborts,eos=done=='True',request_ms=r['total_ms'],**m))
    assert not q and len(raw['texts'])==len(raw['rows'])==len(stats)==48
    return dict(batch=label,graphs=graphs,rows=stats)

def main(out):
    assert __debug__ and not out.exists();proof={__file__:sha(P(__file__))};data={};md=['# TTS 原生日志分解','','每批 48 句，去掉服务就绪之前的预热。依次核对首帧日志、中止原因、最终计时、文本前缀、结束标志和输出长度。直连每帧对应 1920 个采样点，网关有裁剪。最终计时包含达到预算仍没有 EOS 的请求。网关重试前被中止的尝试没有完整的原生计时，只计入外部请求耗时。','','解码包含多项子阶段，列间不能相加。时间为 48 句累计秒数，首帧和首块为原生日志中位毫秒数。','','|路径与版本|帧数|正常结束|无起声中止 / 管道断开|首帧|首块|预测器|主干|声码器|解码|外部请求|','|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for arm,batch,source in [('直连 A','hold08A','direct42'),('直连 B','hold08B','direct42'),('直连 F32','hold33F32','direct53Listen'),('直连 D43','hold43D','direct53Listen'),('网关 F32','clause33F32','gateway53Listen'),('网关 D43','clause43D','gateway53Listen')]:
        p=P('reports',source,'checksums.json');proof[str(p)]=sha(p);data[arm]=collect(batch,json.loads(p.read_bytes()),proof);g=data[arm]['rows'];ab=collections.Counter(k for r in g for k in r['aborts']);total=lambda k:sum(r[k] for r in g)
        row=[arm,str(int(total('frames'))),str(total('eos')),f"{ab['no-onset']} / {ab['broken-pipe']}"]+[f"{statistics.median(r[k] for r in g):.2f}" for k in ['first_frame','first_chunk']]+[f'{total(k)/1000:.3f}' for k in ['pred','talker','codec','decode','request_ms']];md.append('|'+'|'.join(row)+'|')
    for group in ['直连','网关']:
        x,y=[data[group+' '+arm]['rows'] for arm in ['F32','D43']];assert all(u[k]==v[k] for u,v in zip(x,y) for k in ['key','text','frames','eos'])
    md+=['','## 图捕获的共享工作区','','每行按帧数列出使用字节和容量字节。共享容量仅记一次，不能加总，也不能直接等同于整机常驻内存。','']
    for name,d in data.items():
        if name in ['直连 F32','直连 D43']:
            assert len(d['graphs'])==3;md.append(name+'　'+'，'.join(f'{n} 帧 {m}/{s}' for n,m,s in d['graphs'])+'。')
    out.mkdir();(out/'report.md').write_text('\n'.join(md)+'\n');(out/'rows.json').write_text(json.dumps(data,ensure_ascii=False,indent=1,allow_nan=False));proof.update({str(p):sha(p) for p in out.iterdir()});assert all(sha(P(p))==h for p,h in proof.items());(out/'checksums.json').write_text(json.dumps(proof,indent=1));print(*md,sep='\n')
if __name__=='__main__':main(P(sys.argv[1]))
