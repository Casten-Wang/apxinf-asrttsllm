"""Run only via nx_locked.sh. Own all children, never attach to an existing process."""
import os,sys,json,time,socket,subprocess as sp,signal,shutil,hashlib
from pathlib import Path as P
root=P(__file__).resolve().parent
os.chdir(root)
arm,label,parts,*commands=sys.argv[1:]
out=root/'runs'/label
out.mkdir(parents=True,exist_ok=False)
app=root/'apps'/arm
cfg=dict(x.split('=',1) for x in P('B.env').read_text().splitlines() if x)
if arm in ('A','As','Ac','Am','Az','Ah','Ag','Ae'):
    app=root/'apps'/('A' if arm!='Ac' else 'Ac')
    base=P.home()/'.nx16g/backup_sota_20261215'
    for k in list(cfg):
        if k.startswith(('VAD_SPEC','SPEC_','VAD_TEXT','CLAUSE_NEXT','CLAUSE_CONT','LLM_STOP_HOLD','TTS_RETRY','TTS_TEXT','TTS_TRIM')): del cfg[k]
    cfg.update(LLM_BIN=str(base/'llm-server/apxinf-llm-server'),TTS_LIB_DIR=str(base/'tts_nodev_shift'),ASR_SO_DIR=str(base/'asr06cb'),CLAUSE_FIRST_MIN_CHARS='2',CLAUSE_FIRST_MAX_CHARS='6',APXINF_QWEN3TTS_MAX_WINDOW='16',APXINF_TTS_PREFILL_GRAPH_BUCKETS='1',APXINF_LLM_WARM_BUCKETS='0')
else:
    cfg.update(GW_LLM_TEMPERATURE='0',TTS_PUNCT_DEDUP='1',EDGE_WS_GUARD='1',EDGE_PCM_ALIGN='1',EDGE_NOISE_GUARD='1',BARGE_IN_ECHO_GUARD='1',BARGE_IN_ECHO_PLAYOUT='1',TTS_ROBUST_STREAM='1',TTS_ROBUST_GAP_CAP_MS='180',TTS_ROBUST_STALL_MS='1200',TTS_RETRY_NO_DUP_PREFIX='1',VAD_TEXT_QUESTION_FRAMES='12',EDGE_MAX_BUFFER_SECONDS='28')
if P(arm+'.json').exists():cfg.update(json.loads(P(arm+'.json').read_text()))
if 'APP_VARIANT' in cfg:app=root/'apps'/cfg['APP_VARIANT']
assert cfg['APXINF_QWEN3TTS_PREFILL_CACHE_LENGTHS']=='1'
py=cfg['NX_STACK_PY']; host='127.0.0.1'; cfg.update(ASR_HOST=host,ASR_PORT='18401',ASR_ENGINE='qwen3_asr',APXINF_ASR_MODEL_DIR=cfg['ASR_MODEL_DIR'],QWEN3_ASR_SO_DIR=cfg['ASR_SO_DIR'],QWEN3_ASR_PY_ROOT=str(app/'python'),QWEN3_ASR_TOKENIZER_DIR=cfg['ASR_TOKENIZER_DIR'],QWEN3_ASR_LANGUAGE='Chinese',QWEN3_TTS_LIB_DIR=cfg['TTS_LIB_DIR'],APXINF_TTS_MODEL_DIR=cfg['TTS_MODEL_DIR'],APXINF_QWEN3TTS_VOICEPACK=cfg['TTS_VOICEPACK'],QWEN3_TTS_HOST=host,QWEN3_TTS_PORT='18404',RT_HOST=host,RT_PORT='18400',ASR_URL='http://127.0.0.1:18401',LLM_URL='http://127.0.0.1:18402',TTS_URL='http://127.0.0.1:18403',TTS_STREAM_ADDR='127.0.0.1:18404',TTS_STREAM_SR='24000',LLM_PID_FILE=str(out/'llm.pid'),RUN_DIR=str(out),PYTHONUNBUFFERED='1',PYTHONDONTWRITEBYTECODE='1')
(out/'env.json').write_text(json.dumps(cfg,indent=2))
files=[P(cfg['LLM_BIN']),P(cfg['ASR_SO_DIR'])/'apxinf_py.so',P(cfg['TTS_LIB_DIR'])/'apxinf_py.so',*app.rglob('*.py'),app/'web/index.html',*root.glob('*.py'),*root.glob('*/*.py'),*root.glob('*/*.patch'),*root.glob('*/*/*.patch'),*root.glob('*/*.sh'),root/'catalog.json',root/'asr/manifest.jsonl',root/'B.env']
if P(arm+'.json').exists():files.append(root/(arm+'.json'))
(out/'invocation.json').write_text(json.dumps(dict(arm=arm,parts=parts,commands=commands,app=str(app),kernel=os.uname().release),indent=2))
(out/'sha.json').write_text(json.dumps({str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in files},indent=2))
procs={}; start=time.monotonic(); trace=(out/'memory.tsv').open('w',buffering=1); trace.write('sec\tavail_kib\tswap_free_kib\tphase\ttemp_mC\n'); phase='start'; low=99999999; swap=None
power=(out/'power.tsv').open('w',buffering=1);power.write('sec\tphase\tvdd_in_mW\tgpu_Hz\n')
rail=next((p.parent for p in P('/sys/class/hwmon').glob('hwmon*/in1_label') if p.read_text().strip()=='VDD_IN'),None)
gpu=P('/sys/devices/platform/17000000.gpu/devfreq/17000000.gpu/cur_freq')
last_sample=-1
def check():
    global low,swap,last_sample
    d={x.split(':')[0]:int(x.split()[1]) for x in P('/proc/meminfo').read_text().splitlines()}; m=d['MemAvailable']; s=d['SwapFree']; low=min(m,low); swap=s if swap is None else swap
    t=int(P('/sys/class/thermal/thermal_zone8/temp').read_text()); elapsed=time.monotonic()-start
    trace.write(f'{elapsed:.3f}\t{m}\t{s}\t{phase}\t{t}\n')
    if m < 2150*1024 or swap-s>65536 or t>85000 or elapsed>5400 or shutil.disk_usage(root).free<8*2**30 or (root/'STOP').exists(): raise RuntimeError(('safety stop',phase,m,s,t))
    if rail and elapsed-last_sample>=.49:
        last_sample=elapsed
        try:
            watts=int((rail/'in1_input').read_text())*int((rail/'curr1_input').read_text())/1000
            hz=int(gpu.read_text()) if gpu.is_file() else 0
            power.write(f'{elapsed:.3f}\t{phase}\t{watts:.1f}\t{hz}\n')
        except (OSError,ValueError):pass
    for key,p in procs.items():
        if key!='probe' and p.poll()!=None:raise RuntimeError((key,p.returncode,(out/(key+'.log')).read_text(errors='ignore')[-800:]))
    return m//1024

def stop(*_): raise SystemExit(143)
for sig in (signal.SIGTERM,signal.SIGHUP,signal.SIGINT):signal.signal(sig,stop)
try:
    if check()<11500:raise RuntimeError('insufficient initial headroom')
    for port in range(18400,18405):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);sock.bind((host,port))
    for key,port,cmd,ld in [('llm',18402,[cfg['LLM_BIN'],'--model',cfg['LLM_MODEL_DIR'],'--precision','w8a8','--host',host,'--port','18402'],str(P(cfg['LLM_BIN']).parent)),('tts',18404,[py,app/'workers/qwen3_tts_server.py'],cfg['TTS_LIB_DIR']),('asr',18401,[py,app/'workers/asr_worker.py'],cfg['ASR_SO_DIR']),('gw',18400,[py,app/'gateway/app.py'],str(app/'gateway'))]:
        if key not in parts.split(',') and parts!='all':continue
        phase=key; before=check(); print(key,'before MiB',before,flush=True)
        if before<{'llm':6100,'tts':8100,'asr':4800,'gw':2600}[key]:raise RuntimeError('startup headroom')
        env={**os.environ,**cfg,'LD_LIBRARY_PATH':ld+':'+os.getenv('LD_LIBRARY_PATH','')}; stamp=time.monotonic()
        if key=='tts' and 'TTS_ONLY_GEMV' in cfg:env['APXINF_GEMV_V2']=cfg['TTS_ONLY_GEMV']
        with (out/(key+'.log')).open('wb') as log: p=procs[key]=sp.Popen(cmd,stdout=log,stderr=sp.STDOUT,env=env,cwd=app,start_new_session=True)
        (out/(key+'.pid')).write_text(str(p.pid))
        while True:
            check()
            if time.monotonic()-stamp>240:raise TimeoutError(key)
            if key=='tts':
                if 'listening on' in (out/'tts.log').read_text(errors='ignore'):break
            else:
                with socket.socket() as s:
                    s.settimeout(.1)
                    if s.connect_ex((host,port))==0:break
            time.sleep(.1)
        print(key,'ready',round(time.monotonic()-stamp,2),'MiB',check(),flush=True)
        if key in ('tts','asr'):
            paths=[x for x in P(f'/proc/{p.pid}/maps').read_text().splitlines() if 'apxinf_py.so' in x]; assert paths and ld in paths[0],paths[:1]
    import shlex
    for command in commands:
        phase=command.split()[0]; print('RUN',command,flush=True)
        p=procs['probe']=sp.Popen([py,*shlex.split(command)],env={**os.environ,**cfg},start_new_session=True)
        while p.poll() is None:check();time.sleep(.1)
        if p.returncode:raise RuntimeError(('probe',p.returncode))
finally:
    for sig in (signal.SIGCONT,signal.SIGTERM,signal.SIGKILL):
        for p in reversed(list(procs.values())):
            if p.poll() is None:
                try:os.killpg(p.pid,sig)
                except ProcessLookupError:pass
        if sig==signal.SIGTERM:
            for p in procs.values():
                try:p.wait(timeout=1)
                except sp.TimeoutExpired:pass
    for p in procs.values():p.wait(timeout=5)
    print('min MiB',low//1024,'reaped',list(procs),flush=True)
