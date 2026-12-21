from replay_packets import *
import itertools
class StopWire(Framed):
    async def sock_recv(self,*args):
        if self.index==0:raise asyncio.CancelledError
        return await super().sock_recv(*args)
async def check():
    src=P('apps/Z/gateway/session_orchestrator.py').read_text();cfg={**j.BASE_ENV,**json.loads(P('Z23.json').read_text())}
    click=transient();tone=b'\x00\x08'*1560;quiet=bytes(48*900)
    with patch.dict(os.environ,cfg,clear=True):
        for fragment in ([click],[click[:239],click[239:]],[click,bytes(4800)]*4,[click*1+click[:240]],[],[b'\0'*20]):
            for ending in ([],[quiet]):
                w=Framed([fragment+ending,[tone]]);v=j.session_type(src,w);meta={}
                pcm=[p async for p in v._tts_stream_clause('甲。',1,0,meta)]
                assert pcm==[tone] and meta['attempts']==2 and not meta['failed'] and w.inflight==0 and w.closed==2,(meta,w.closed)
        w=StopWire([[click,tone],[tone]]);v=j.session_type(src,w);meta={}
        try:await v._tts_stream_clause('甲。',1,0,meta).__anext__()
        except asyncio.CancelledError:pass
        else:raise AssertionError
        assert not w.inflight and w.closed==len(w.sent)==1
        print('PASS cancel before confirmation and 12 transient/short/empty scenarios')
    for label in ['ttsB','langA','langB','langT23']:
        results=[]
        for row,r in zip(json.loads(P('runs',label,'results.json').read_text())['rows'],json.loads(P('reports/evidence/Z23-'+label+'-wire.json').read_text())):
            assert row['key']+'_'+str(row['round'])==r['key']
            if not r['X']['indices']:continue
            def at(q):
                z=r[q]; k=next((i for i,c in enumerate(itertools.accumulate(z['lengths'])) if c>=3600),-1);return row['arrivals_ms'][z['indices'][k]]
            results.append((r['key'],round(at('candidate')-at('X'),2)))
        print(label,'accepted',len(results),'additional wait at 150ms prebuffer',[(k,t) for k,t in results if t])
if __name__=='__main__':asyncio.run(check())
