"""Find first released frame on the recorded worker clock, no simulated network."""
from test_onset import *
import struct
class Framed(j.FakeWire):
    def socket(self,*a):
        self.frames=iter(next(self.attempts)); self.index=-1;return self
    async def sock_recv(self,*a):
        data=next(self.frames,b'');self.index+=1
        return struct.pack('<I',len(data))+data+(b'' if data else b'Q1OK')
async def replay(src,p):
    wire=Framed([p, p]); v=j.session_type(src,wire);meta={};out=[];indices=[]
    async for packet in v._tts_stream_clause('甲。',1,0,meta):
        out.append(packet);indices.append(wire.index)
    return dict(lengths=[len(x)//2 for x in out],digest=hashlib.sha256(b''.join(out)).hexdigest(),indices=indices,meta=meta,attempts=len(wire.sent),closed=wire.closed,inflight=wire.inflight)
async def main(arm):
    src=[P('apps',x,'gateway/session_orchestrator.py').read_text() for x in ('X',arm)]
    cfg={**j.BASE_ENV,**json.loads(P(arm+'23.json').read_text())}
    with patch.dict(os.environ,cfg,clear=True):
        for label in ('ttsB','langA','langB','langT23'):
            root=P('runs',label);results=[]
            for r in json.loads((root/'results.json').read_text())['rows']:
                k=r['key']+'_'+str(r['round']);pcm=(root/'pcm'/(k+'.pcm')).read_bytes();p=[];i=0
                for n in r['packet_samples']:p.append(pcm[i:i+2*n]);i+=2*n
                assert i==len(pcm) and hashlib.sha256(pcm).hexdigest()==r['sha256']
                a,b=[await replay(s,p) for s in src];diff=[key for key in a if a[key]!=b[key]]
                assert set(diff)<={'lengths','indices'} and a['inflight']==0 and a['attempts']==a['closed'],(label,k,diff)
                if arm!='Y':assert 'lengths' not in diff
                t=r['arrivals_ms'];delta=round(t[b['indices'][0]]-t[a['indices'][0]],2) if b['indices'] else None
                if diff:print(label,k,diff,[q['indices'][0] for q in (a,b)],delta)
                results.append(dict(key=k,X=a,candidate=b,extra_first_ms=delta))
            with P('reports/evidence',arm+'23-'+label+'-wire.json').open('x') as f:json.dump(results,f,indent=1)
            print(label,len(results),'validated')
if __name__=='__main__':asyncio.run(main(sys.argv[1]))
