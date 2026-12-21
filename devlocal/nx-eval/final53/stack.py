"""Admit the short-window decoder only for short and repeated conversation turns."""
import sys,json,subprocess
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from final43 import codec_audit as c
from final47.ablate import SMOKE,ROOT,rows,call,digest
from matched import admit,identity,validate_rows,summarize
from paced14.run import verify
CMD=' '.join(SMOKE.split()[:4]); FIT='fitD53'; D=P('runs',FIT); ARM='D43'; PREFIX='codec53'; TURN=PREFIX+'-turns'

def setup():
    c.frozen(set(),False)
    for path in ('direct','gateway'):c.verify(P('reports',path+'53Listen'))
    a,files=identity(P('runs/fitF32'),'F32');cfg=json.loads(P('D43.json').read_bytes())
    for n,mode in zip(c.ARMS[ARM],c.PATHS):
        c.audit_run(n,ARM,'tts/thermal.py '+mode,set());r=summarize(P('runs',n));assert r['min_available_MiB']>8200 and not r['extra_swap_MiB']
    lib=cfg['TTS_LIB_DIR']+'/apxinf_py.so'
    files.pop(a['TTS_LIB_DIR']+'/apxinf_py.so');files[lib]=c.NEW_LIB
    for f in ['D43.json','paced14/voice.py','meeting10/meeting_probe.py','readback/readback.py']:files[ROOT+'/'+f]=digest(P(f))
    return files

def smoke():
    admit(ARM,FIT,CMD.split()[1:]);cfg,h=identity(D,ARM);assert setup().items()>=h.items()
    expected=identity(P('runs/fitF32'),'F32')[0];expected.update(json.loads(P('D43.json').read_bytes()));expected['QWEN3_TTS_LIB_DIR']=expected['TTS_LIB_DIR']; assert cfg==expected
    assert json.loads((D/'invocation.json').read_bytes())['commands']==[CMD]
    rs=rows(D);assert validate_rows(CMD,rs,{r['id']:r for r in json.loads(P('catalog.json').read_bytes())})==3
    for a,b in zip(rs,rows(P('runs/fitF32'))):
        assert all(a[k]==b[k] for k in ('id','sha256','reply','asr'))
        t=[e for _,e in a['events'] if e['type']=='tts_clause'];assert t and not any(e['failed'] or e['tail_cut'] for e in t)
        assert (D/(a['tag']+'.wav')).stat().st_size==P('runs/fitF32',b['tag']+'.wav').stat().st_size
    assert summarize(D)['min_available_MiB']>2650

def main(mode):
    assert __debug__ and mode in ['run','check','plan'];files=setup()
    if mode=='plan':return print(CMD,len(files))
    if mode=='run':
        for n in [FIT,TURN,'rbCodec53']:assert not P(n+'.log').exists() and not P('runs',n).exists()
        call('ssh','nx','cd '+ROOT+' && test ! -e runs/'+FIT+' && test ! -e runs/'+TURN+' && test ! -e runs/rbCodec53 && sha256sum --quiet -c -',input=''.join(f'{v}  {k}\n' for k,v in files.items()).encode())
        call('./bench.sh',ARM,FIT,'all',CMD)
    smoke();verify(ARM,PREFIX,FIT,'turns',mode=='run')
    if mode=='run':call('./validation.sh','rb','rbCodec53',TURN)
if __name__=='__main__':main(sys.argv[1])
