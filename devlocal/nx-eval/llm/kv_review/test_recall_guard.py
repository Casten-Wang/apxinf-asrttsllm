#!/usr/bin/env python3
"""Offline tests. No server, board, sensor, guard, or HTTP client used."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
import recall_guard as rg


class Probe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest,cls.plan=rg.prepare(71)

    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=rg.HERE)
        self.addCleanup(tmp.cleanup)
        self.run_dir=Path(tmp.name)
        self.log=self.run_dir/'recall_wr.jsonl'
        self.thermal=self.run_dir/'thermal.jsonl'
        self.first=next(i for i,p in enumerate(self.plan) if not p['body']['kv_reset'])
        self.count=0
        # A read-only historical guard archive supplies the inventory and environment.
        # Mock only in-memory inputs of the local archive reader for new plan fields.
        saved=rg.ROOT/'runs'/'llmPrompt02'
        self.meta={f:rg.read(saved/f) for f in ('env.json','sha.json','invocation.json')}
        env=self.meta['env.json']
        env['RUN_DIR']=str(Path(env['RUN_DIR']).parent/self.run_dir.name)
        self.meta['invocation.json']['commands']=[rg.command(self.manifest)]
        real_read=rg.read
        def archived(path):
            if path.parent==self.run_dir and path.name in self.meta:return self.meta[path.name]
            return real_read(path)
        p=patch.object(rg,'read',side_effect=archived)
        self.addCleanup(p.stop)
        p.start()

    def response(self,endpoint,body):
        self.assertEqual(endpoint,rg.ENDPOINT)
        hit=not body['kv_reset']
        self.count+=int(hit)
        n=20*body['kv_turn']
        return dict(text='合成',token_ids=[10],completion_tokens=1,last_sample=2,prompt_tokens=n,
                    kv_hits=self.count,kv_hit=hit,kv_cached_tokens=n-20 if hit else 0,
                    kv_reason='hit' if hit else 'reset',ttft_ms=1,total_ms=2)

    def record(self,call=None):
        with contextlib.redirect_stdout(io.StringIO()):
            rg.record(self.run_dir,self.manifest,self.plan,call or self.response,
                      lambda:dict(start_mC=77000,before_mC=78000,wait_s=.5))

    def verify(self):
        return rg.verify(self.run_dir,self.manifest,self.plan)

    def test_reproducible_launch(self):
        self.assertEqual(rg.prepare(71),(self.manifest,self.plan))
        self.assertNotEqual(rg.prepare(72)[0]['plan_sha256'],self.manifest['plan_sha256'])
        self.assertEqual(len(self.manifest['sources']),7)
        self.assertEqual(rg.command(self.manifest).split(),[rg.ENTRY,'--seed','71','--send',rg.digest(self.manifest)])
        self.assertEqual(len(rg.validate_meta(self.run_dir,self.manifest)['binary']),64)

    def test_reject_wrong_source_config_or_command(self):
        env=self.meta['env.json']
        root=Path(env['RUN_DIR']).parents[1]
        for obj,key,value in [(self.meta['invocation.json'],'commands',['other']),
                              (env,'APXINF_LLM_KV_PROMPT_ONLY','0'),
                              (self.meta['sha.json'],str(root/'KUP.json'),'0'*64),
                              (self.meta['sha.json'],str(root/'llm/common.py'),'0'*64)]:
            with self.subTest(field=key),patch.dict(obj,{key:value}),self.assertRaises(ValueError):
                rg.validate_meta(self.run_dir,self.manifest)

    def test_temperature(self):
        sensor=Mock()
        pause=Mock()
        sensor.read_text.side_effect=['77000','78000','76789','84000','9999','81000']
        clock=Mock(side_effect=[0,0,0,0,.5,0,0,0,0,0,90,90])
        self.assertEqual(rg.admit(sensor,clock,pause)['wait_s'],0)
        self.assertEqual(rg.admit(sensor,clock,pause),dict(before_mC=78000,start_mC=76789,wait_s=.5))
        for cause in ('high','invalid','timeout'):
            with self.subTest(cause=cause),self.assertRaisesRegex(ValueError,'thermal stop'):
                rg.admit(sensor,clock,pause)
        pause.assert_called_once_with(.5)

    def test_synthetic_round_trip_and_no_overwrite(self):
        self.record()
        report=self.verify()
        self.assertEqual((report['requests'],report['hits'],report['all_exact']),(128,32,True))
        for arm in report['arms'].values():
            self.assertEqual((arm['pairs'],arm['hit_count'],arm['full_old_prefix']),(32,16,16))
            self.assertEqual(len(arm['needs_semantic_review']),16)
        with self.assertRaises(FileExistsError):self.record()

    def test_drift_and_partial_prefix(self):
        self.record()
        rows=list(map(json.loads,self.log.read_text().splitlines()))
        row=rows[self.first]
        row['response']['last_sample']+=1
        row['response']['kv_cached_tokens']-=1
        self.log.write_text('\n'.join(map(json.dumps,rows)))
        report=self.verify()
        self.assertFalse(report['all_exact'])
        arm=report['arms'][row['arm']]
        self.assertEqual(arm['full_old_prefix'],15)
        self.assertEqual(arm['hit_changes'],[[row['key'],row['turn']]])

    def test_reject_bad_response_and_incomplete_trace(self):
        self.record()
        lines=self.log.read_text().splitlines()
        for key,value in [('kv_reason','reset'),('kv_hit',False),('kv_hits',2),('kv_hits',True),
                          ('kv_cached_tokens',21),('token_ids',None),('ttft_ms',3)]:
            with self.subTest(key=key),self.assertRaises(ValueError):
                changed=lines.copy()
                row=json.loads(changed[self.first])
                row['response'][key]=value
                changed[self.first]=json.dumps(row)
                self.log.write_text('\n'.join(changed))
                self.verify()
        self.log.write_text('\n'.join(lines[:-1]))
        with self.assertRaisesRegex(ValueError,'missing or extra'):self.verify()

    def test_reject_bad_admission_record(self):
        self.record()
        lines=self.thermal.read_text().splitlines()
        for key,value in [('index',2),('start_mC',77001),('before_mC',84000),('wait_s',91),('body_sha256','')]:
            with self.subTest(key=key),self.assertRaisesRegex(ValueError,'bad thermal'):
                row=json.loads(lines[0])
                row[key]=value
                self.thermal.write_text('\n'.join([json.dumps(row)]+lines[1:]))
                self.verify()

    def test_preserve_first_invalid_row_then_stop(self):
        call=Mock(side_effect=lambda url,b:dict(self.response(url,b),token_ids=None))
        with self.assertRaisesRegex(ValueError,'token evidence'):self.record(call)
        self.assertEqual(call.call_count,1)
        self.assertEqual(len(self.log.read_text().splitlines()),1)


if __name__=='__main__':unittest.main()
