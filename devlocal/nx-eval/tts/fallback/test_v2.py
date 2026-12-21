"""Offline only. Reuse the v1 Unix socket tests with W23 packet sizes and v2 patch."""
import asyncio
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

import generate as g
import generate_v2 as v2
import pair
import probe
import stage_pair as stage

# Execute an isolated copy of the suite, without mutating test_fallback imports.
spec=importlib.util.spec_from_file_location('offline640',g.HERE/'test_fallback.py')
t=importlib.util.module_from_spec(spec)
with patch.object(g,'gateway',v2.gateway):
    spec.loader.exec_module(t)
t.BASE['TTS_RETRY_ABORT_MS']='640'
t.Q=t.Q[:15360]


class Protocol640(t.Protocol):
    def setUp(self):
        super().setUp()
        override=patch.object(g,'worker',v2.worker)
        override.start()
        self.addCleanup(override.stop)

    async def test_exact_threshold_allowlist(self):
        for limit in [635,639,640,641,645,900]:
            with self.subTest(limit=limit),patch.dict(os.environ,TTS_RETRY_ABORT_MS=str(limit)):
                runner=t.Runner([[t.np.zeros(21600)],[t.A]])
                wire=t.Wire(runner)
                data,meta=await wire.run()
                self.assertEqual(data,t.pcm(t.A))
                self.assertEqual(bool(meta.get('onset_retry_v1')),limit in (640,900))
                self.assertEqual(bool(runner.calls[-1][1]),limit in (640,900))

    async def test_real_gateway_capture(self):
        # Import the full patched class. Unused VAD/HTTP dependencies stay unloaded.
        sys.path.insert(0,str(g.HERE.parent))
        from mandarin import texts
        from tts_probe import measure
        stubs=dict(httpx=SimpleNamespace(),fastapi=SimpleNamespace(WebSocket=object),
                   clause_splitter=SimpleNamespace(AdaptiveClauseSplitter=object),
                   turn_detector=SimpleNamespace(TurnDetector=object))
        ns={'__name__':'gateway_offline'}
        with patch.dict(sys.modules,stubs):
            exec(compile(t.GW,g.GW,'exec'),ns)
        base=dict(line.split('=',1) for line in (g.ROOT/'B.env').read_text().splitlines() if line)
        base.update(stage.read(g.ROOT/'W23.json'),TTS_PUNCT_DEDUP='1')
        outputs=[]
        for value in ('0','1'):
            # Only the first attempt of retry is silent. Capture real W candidate
            # handling for all 24 lines while every synthetic reply is predictable.
            scripts=[]
            for key in texts:
                if key=='retry':scripts.append([t.Q])
                scripts.append([t.A])
            wire=t.Wire(t.Runner(scripts))
            ns.update(socket=wire,asyncio=SimpleNamespace(**{**vars(asyncio),'get_running_loop':lambda:wire}))
            cls=ns['VoiceSession']
            sess=cls.__new__(cls)
            sess._tts_stream_host,sess._tts_stream_port='offline',0
            sess.tts_stream_sr,sess._trace=24000,False
            sess._tts_inflight,sess._tts_idle=0,asyncio.Event()
            sess._tts_idle.set()
            with tempfile.TemporaryDirectory(dir=g.HERE) as tmp, patch.dict(os.environ,{**base,stage.FLAG:value}),contextlib.redirect_stdout(io.StringIO()):
                rows=await probe.capture(sess,texts,measure,Path(tmp))
                await asyncio.gather(*wire.jobs)
                self.assertEqual(len(rows),24)
                self.assertEqual(len(wire.runner.calls),25)
                self.assertEqual(ns['_GLOBAL_TTS_STATE']['inflight'],0)
                self.assertEqual(bool(rows[5]['gateway'].get('onset_retry_v1')),value=='1')
                self.assertEqual(rows[5]['gateway']['attempts'],2)
                self.assertTrue(all(not row['gateway']['failed'] and row['active_ms']==200 for row in rows))
                outputs.append(rows)
        self.assertEqual([r['gateway']['candidates'] for r in outputs[0]],[r['gateway']['candidates'] for r in outputs[1]])
        self.assertEqual(outputs[1][5]['gateway']['tts_text'],texts['retry'])
        self.assertNotEqual(outputs[0][5]['gateway']['tts_text'],texts['retry'])
        print('W23 changed primary',[(r['key'],r['gateway']['candidates'][0]) for r in outputs[0] if r['gateway']['candidates'][0]!=texts[r['key']]])

    async def test_worker_rejects_unlisted_limit(self):
        class C:
            def __init__(self,n):self.n=n
            def recv(self,_):return (json.dumps(dict(text=t.TEXT,completion_v1=True,onset_offer_v1=True,
                                                      stop_silence_v1=[.01,self.n,1200]))+'\n').encode()
        worker=t.worker()
        for limit in [635,639,640,641,645,900]:
            self.assertEqual(worker.read_request(C(limit))[1].offer,limit in (640,900))
        with patch.dict(os.environ,{stage.FLAG:'0'}):
            self.assertFalse(worker.read_request(C(640))[1].offer)


class Offline(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=g.HERE)
        self.addCleanup(tmp.cleanup)
        self.tmp=Path(tmp.name)

    def test_apply_all_legacy_and_app(self):
        stage.verify(g.ROOT,g.HERE/'inputs.sha256')
        stage.verify(g.HERE,g.HERE/'release.sha256')
        for name,data in v2.generate().items():
            self.assertEqual((g.HERE/name).read_text(),data)
        subprocess.run(['bash','-n',str(g.HERE/'build_fallback.sh')],check=True)
        with patch.dict(os.environ,{'RUN_DIR':str(self.tmp)}):
            self.assertRaises(ValueError,stage.guarded,'none','W23','FB2TestBuild','invalid')

    def test_configuration_receipt_and_collision(self):
        root=self.tmp
        tag='FB2Test'
        shutil.copytree(g.W,root/'apps/W')
        shutil.copyfile(g.ROOT/'W23.json',root/'W23.json')
        lib=stage.library(root,tag)
        lib.parent.mkdir(parents=True)
        lib.write_bytes(b'placeholder')
        out=root/'runs'/(tag+'Build')
        out.mkdir(parents=True)
        payload=hashlib.sha256(pair.payload_text().encode()).hexdigest()
        record=dict(source=tag,lib=str(lib),sha256=stage.sha(lib),payload=payload)
        stage.write_new(out/'build.json',record)
        with patch.object(stage,'HERE',self.tmp):
            (self.tmp/'payload.sha256').write_text(pair.payload_text())
            self.assertEqual(stage.validate_build(root,tag),record)
            self.assertRaises(ValueError,stage.validate_build,root,tag,'0'*64)
            lib.write_bytes(b'changed')
            self.assertRaises(ValueError,stage.validate_build,root,tag)
        stage.stage(root,out,tag,record)
        self.assertRaises(ValueError,stage.reserve,root,tag)
        self.assertEqual(stage.sha(root/'apps/W'/g.WORKER),g.APP_HASH[g.WORKER])
        off,on=[stage.read(root/(tag+suffix+'.json')) for suffix in ('Off','On')]
        self.assertEqual(off.pop(stage.FLAG),'0')
        self.assertEqual(on.pop(stage.FLAG),'1')
        self.assertEqual(off,on)
        self.assertEqual(on['TTS_RETRY_ABORT_MS'],'640')
        self.assertEqual(on['APXINF_TTS_ZH_ONSET'],'0')
        self.assertEqual(on['TTS_LIB_DIR'],str(lib.parent))
        self.assertEqual((root/'apps'/tag/g.GW).read_text(),v2.gateway((g.W/g.GW).read_text()))

    def test_no_run_is_local_only(self):
        for arg in ('FB2..','FB2A','W23','FB2Bad/xyz','FB2x\nabc','FB2'+'x'*25):
            self.assertRaises(ValueError,stage.tag,arg)
        with patch.object(subprocess,'run',side_effect=AssertionError('unexpected process')), contextlib.redirect_stdout(io.StringIO()) as text:
            pair.main(['FB2DryRun','--on-first'])
            self.assertIn('LOCAL PLAN ONLY',text.getvalue())
            self.assertLess(text.getvalue().index('FB2DryRunOn'),text.getvalue().index('FB2DryRunOff'))
            self.assertFalse((g.HERE/'FB2DryRun').exists())
        with patch.object(pair,'ROOT',self.tmp):
            (self.tmp/'FB2DryRunOff.log').touch()
            self.assertRaises(ValueError,pair.preflight,'FB2DryRun','FB2DryRunBuild')

    def test_mocked_probe_pair_with_silence_and_drift(self):
        sys.path.insert(0,str(g.HERE.parent))
        from tts_probe import measure
        from mandarin import texts
        class Dummy:
            _tts_inflight=0
            async def _tts_stream_clause(self,text,epoch,idx,meta):
                current=meta.pop('_onset_current',None)
                meta.update(candidates=[text],attempts=1,tts_text=text,failed=epoch==1,tail_cut=epoch==2)
                if epoch==1: return
                if epoch==3 and current and current():meta.update(onset_retry_v1=True,attempts=2)
                yield t.pcm(t.A)
        lib=stage.library(stage.NX,'FB2Test')
        record=dict(lib=str(lib),sha256='lib',payload=hashlib.sha256(pair.payload_text().encode()).hexdigest())
        app={stage.WORKER:'w',stage.GW:'g'}
        hashes={str(lib):'lib'}
        path=str(stage.NX/'apps/FB2Test')
        hashes.update({path+'/'+p:d for p,d in app.items()})
        arms=[]
        for value in ('0','1'):
            folder=self.tmp/('FB2Test'+('On' if value=='1' else 'Off'))
            folder.mkdir()
            (folder/'payload.sha256').write_text(pair.payload_text())
            (folder/'tts.log').write_text('[q3tts] onset_retry_v1 same_text=1\n[tts-onset] original=468 next=445\n' if value=='1' else '')
            stage.write_new(folder/'invocation.json',dict(arm=folder.name,parts='tts',app=path))
            stage.write_new(folder/'sha.json',hashes)
            stage.write_new(folder/'env.json',dict(APP_VARIANT='FB2Test',TTS_LIB_DIR=str(lib.parent),RUN_DIR='r',LLM_PID_FILE='p',
                          TTS_RETRY_ABORT_MS='640',APXINF_TTS_ZH_ONSET='0',**{stage.FLAG:value}))
            with patch.dict(os.environ,{stage.FLAG:value}),contextlib.redirect_stdout(io.StringIO()):
                asyncio.run(probe.capture(Dummy(),texts,measure,folder))
            arms.append(pair.evidence(folder,value=='1',record,app))
        result=pair.compare(*arms)
        self.assertEqual(result['nontriggered_drift'],[])
        self.assertEqual(result['off']['failed'],['ack'])
        self.assertEqual(result['on']['silent'],['ack'])
        self.assertEqual(result['on']['ack'],['confirm'])
        self.assertEqual(len(result['pairs']),24)
        self.assertEqual(result['on']['tail_cut'],['name'])
        self.assertTrue(result['observed_native_change'])
        arms[1][1]['rows'][3]['sha256']='changed'
        self.assertEqual(pair.compare(*arms)['nontriggered_drift'],['pause'])
        (folder/'tts.log').write_text('')
        self.assertRaises(ValueError,pair.evidence,folder,True,record,app)
        (folder/'pcm/ack_0.pcm').write_bytes(b'bad')
        with self.assertRaisesRegex(ValueError,'PCM'):pair.evidence(folder,True,record,app)


if __name__=='__main__':unittest.main()
