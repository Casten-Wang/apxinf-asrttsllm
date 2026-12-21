"""Replay identical recorded packets against both gateway methods, with no network."""
import asyncio,hashlib,json,sys,os,wave
from pathlib import Path as P
from unittest.mock import patch
sys.path.insert(0,str(P('tts/extra').resolve()))
import check_j as j

def transient():
    path=P('runs/refB-common'); rows=list(map(json.loads,(path/'voice.jsonl').read_text().splitlines())); samples=[]
    for r in rows:
        if r['id'] not in ('w06_long_input','p04_long_pause600'):continue
        clauses=[x for t,x in r['events'] if x['type']=='tts_clause']; c=clauses[4];assert c['tail_cut'] and c['speech_ms']==c['audio_ms']==10 and not c['failed']
        with wave.open(str(path/(r['tag']+'.wav'))) as f:
            assert f.getnframes()==sum(x['audio_ms']*24 for x in clauses) and f.getframerate()==24000
            f.setpos(int(sum(x['audio_ms']*24 for x in clauses[:4])));samples.append(f.readframes(240))
    assert len(samples)==2 and samples[0]==samples[1];return samples[0]

async def main():
    src=[P('apps',arm,'gateway/session_orchestrator.py').read_text() for arm in 'XY']
    cfg={**j.BASE_ENV,**json.loads(P('Y23.json').read_text()),'TTS_COMPLETION_V1':'0'}
    click=transient();quiet=bytes(1300*48);tone=b'\x01\x08'*(65*24)
    with patch.dict(os.environ,cfg,clear=True):
        for ms in (5,10,15):
            first=(click*2)[:ms*48];cases=[[first,quiet],[tone]]
            old,new=[await j.wire_check(s,cases) for s in src]
            assert old[1]['tail_cut'] and not old[1]['failed'] and old[2]==1
            assert new[0]==[tone] and not new[1]['failed'] and new[2:]==(2,2,0)
            fail=await j.wire_check(src[1],[[first,quiet],[first]])
            assert fail[1]['failed'] and not fail[0] and fail[2:]==(2,2,0)
        for signal in [[click,tone],[click,bytes(300*48),tone],[tone[:960],quiet],[tone,tone]]:
            old,new=[await j.wire_check(s,[signal,[tone]]) for s in src]
            assert b''.join(old[0])==b''.join(new[0]) and old[1:]==new[1:] and new[2]==1
        for arm in ['langA','langB','langT23']:
            p=P('runs',arm);same=0;delays=[];valid=0;skipped=[]
            for item in json.loads((p/'results.json').read_text())['rows']:
                pcm=(p/'pcm'/(item['key']+'_0.pcm')).read_bytes();assert hashlib.sha256(pcm).hexdigest()==item['sha256']
                packets=[];offset=0
                for n in item['packet_samples']:
                    packets.append(pcm[offset:offset+2*n]);offset+=2*n
                assert offset==len(pcm)
                old,new=[await j.wire_check(s,[packets,[tone]]) for s in src]
                assert b''.join(old[0])==b''.join(new[0]) and old[1:]==new[1:],item['key']
                same+=1
                if new[2]==1:
                    valid+=1
                    if old[0][0]!=new[0][0]:delays.append(item['key'])
                else:skipped.append(item['key'])
            print(arm,'unchanged PCM + outcome',same,'accepted first try',valid,'changed first packet',delays,'initial attempts rejected',skipped)
    print('PASS transient replay. Synthesized silence appended to extracted 10 ms snippet, second attempt mocked.')
if __name__=='__main__':asyncio.run(main())
