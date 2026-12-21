"""Read-only archive regressions and synthetic local fixtures, without ASR or TTS."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import paired_tts as p


def write(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False))


def batch(data,mode):
    return next(g for g in data['batches'] if g['mode']==mode)


class Evidence(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=p.HERE)
        self.addCleanup(tmp.cleanup)
        self.runs=Path(tmp.name)/'runs'
        self.runs.mkdir()

    def make(self,mode,arm):
        fb=mode=='fallback'
        name=(p.FB if fb else mode+'trial')+arm
        root=self.runs/name
        (root/'pcm').mkdir(parents=True)
        texts,refs=p.base.clause_eval.corpus('dev' if fb else 'holdout')
        gateway=mode!='direct'
        logs=[]
        if fb:
            app='/fixture/apps/'+p.FB
            setup=self.runs/(p.FB+'Build')
            setup.mkdir(exist_ok=True)
            env={p.FLAG:str(int(arm=='On')), 'APP_VARIANT':p.FB,'TTS_LIB_DIR':'/fixture/lib',
                 'APXINF_TTS_ZH_ONSET':'0','TTS_RETRY_ABORT_MS':'640','TTS_STREAM_SR':'24000'}
            write(root/'env.json',env); write(setup/(name+'.json'),env)
            (root/'payload.sha256').write_text('fixture')
            sha=p.digest(root/'payload.sha256')
            record=dict(source=p.FB,lib='/fixture/lib/a.so',payload=sha,sha256='c'*64)
            apps={'gateway/session_orchestrator.py':'a'*64,'workers/qwen3_tts_server.py':'b'*64}
            write(setup/'pair.json',dict(app=apps,build=record,arms=[p.FB+'Off',p.FB+'On']))
            write(setup/'build.json',record)
            write(root/'sha.json',{record['lib']:record['sha256'],**{app+'/'+k:v for k,v in apps.items()}})
            cmd=f"tts/fallback/{p.FB}/x/probe.py {p.FB} {p.FB} {arm} {sha} {record['sha256']}"
            write(root/'invocation.json',dict(parts='tts',arm=name,commands=[cmd],app=app))
            if arm=='On':
                logs.extend(['[q3tts] onset_retry_v1 same_text=1','[tts-onset] original=468 next=17'])
        else:
            write(root/'invocation.json',dict(parts='tts',arm=arm,commands=['tts/thermal.py '+mode]))
            write(root/'sha.json',{'/fixture/tts/'+f:p.digest(p.TTS/f) for f in ('tts_probe.py','heldout.py','clause_eval.py','thermal.py')})
            write(root/'references.json',refs)
            (root/'thermal.jsonl').write_text(''.join(json.dumps(dict(index=i+1,start_mC=75000,before_mC=76000,wait_s=1))+'\n' for i in range(48)))
        payload=dict(texts=texts,rounds=1,rows=[],issues=[])
        if gateway:
            payload['scope']='gateway_clause'
            if not fb: payload['mode']='holdout'
        else:
            h=p.base.heldout
            (root/'plan.json').write_bytes(h.encode(h.frozen()))
            write(root/'heldout.json',dict(plan_sha256=h.PIN,script_sha256=p.digest(p.TTS/'heldout.py'),probe_sha256=p.digest(p.TTS/'tts_probe.py')))
            payload.update(plan_sha256=h.PIN,attempts=[])
        for i,(key,text) in enumerate(texts.items()):
            tone=b'\x00\x08'*2880
            content=bytes(len(tone)) if i==0 and arm!='On' else tone[:480]+bytes(len(tone)-480) if i==1 else tone
            (root/'pcm'/(key+'_0.pcm')).write_bytes(content)
            row=dict(key=key,round=0,**p.base.tts_probe.measure([content],[0],120))
            if gateway:
                g=dict(candidates=[text],failed=i==0 and arm!='On',tail_cut=i==2,attempts=1)
                if fb and arm=='On' and i==0:
                    g.update(onset_retry_v1=True,attempts=2)
                row.update(gateway=g)
                if not fb: row.update(metadata=arm!='A')
            else:
                logs.append(f'[q3tts] text={text[:24]!r} chunks=1 first=0ms total=120ms complete={i!=2}')
                payload['attempts'].append(dict(key=key,status='captured',sha256=row['sha256']))
            payload['rows'].append(row)
        write(root/'results.json',payload)
        (root/'tts.log').write_text('\n'.join(logs)+'\n')
        return root

    def test_real_mandarin(self):
        runs=p.ROOT/'runs'
        idx=p.base.rb.readbacks([runs/'rbMandarin'],[])
        arms=[p.load(runs/('lang'+arm),'lang','lang',idx) for arm in ('A','B','T23')]
        for a in arms:
            s=a['summary']
            self.assertEqual((s['valid'],s['strict'],s['readback']), (24,20,{'ok':24}))
            self.assertEqual(s['silent']['positive'],['retry','story','polyphone','rhetorical'])
            self.assertEqual(s['silent']['positive'],s['incomplete']['positive'])
            self.assertIsNone(s['retries']['total'])
        z=p.paired(arms[1],arms[2],'lang')
        self.assertEqual(len(z['same']),3)
        self.assertEqual(z['all']['first_ms']['n'],24)
        self.assertEqual(z['all']['raw_voice_ms']['n'],20)
        self.assertAlmostEqual(z['strict']['weighted_rtf'][1],.7036,places=4)
        self.assertEqual([(s['edits'],s['ref_chars']) for s in z['literal']['scores']],[(46,291)]*2)

    def test_hold08_b(self):
        root=p.ROOT/'runs/hold08B'
        s=p.load(root,'direct','hold08',{})['summary']
        self.assertEqual([len(s['costs'][k]['keys']) for k in ('zero','ten','short','late','known_failure')],[6,2,8,2,9])
        self.assertEqual(s['costs']['ten']['keys'],['h_entity01','h_neg04'])
        self.assertAlmostEqual(s['costs']['short']['share'],.460083754)
        self.assertAlmostEqual(s['timing']['active_ok']['weighted_rtf'],.786260633)
        self.assertEqual(s['timing']['probe_ok']['audio_n'],38)

    def test_separate_domains_and_missing_metadata(self):
        for mode in ('direct','holdout'):
            for arm in ('A','B'):
                self.make(mode,arm)
        data=p.audit(self.runs)
        g=batch(data,'holdout'); d=batch(data,'direct')
        self.assertEqual([len(k['pairs']) for k in (g,d)],[1,1])
        self.assertEqual(g['runs'][0]['summary']['failed']['known'],0)
        self.assertEqual(g['runs'][1]['summary']['failed']['known'],48)
        self.assertEqual(g['pairs'][0]['strict']['first_ms']['n'],0)
        self.assertEqual(d['pairs'][0]['strict']['first_ms']['n'],45)
        self.assertEqual(d['pairs'][0]['all']['first_ms']['left']['p50'],0)
        self.assertEqual(d['pairs'][0]['all']['raw_voice_ms']['n'],47)
        self.assertEqual(d['pairs'][0]['all']['raw_sustained_ms']['n'],46)
        self.assertIn('回读缺少双臂证据',p.render(data))
        self.assertNotIn('100.00%)，完全一致',p.render(data))

    def test_thermal_invalid_and_missing(self):
        root=self.make('direct','B')
        path=root/'thermal.jsonl'; raw=path.read_text()
        path.write_text(raw.replace('75000','76000',1))
        self.assertIn('控温记录',p.render(p.audit(self.runs)))
        path.unlink()
        self.assertIn('控温放行记录不满',p.render(p.audit(self.runs)))

    def test_fb_trigger_drift_and_invalid_flag(self):
        self.make('fallback','Off'); on=self.make('fallback','On')
        data=p.audit(self.runs); g=batch(data,'fallback')
        self.assertEqual(g['runs'][1]['source']['switch']['native_changes'],1)
        self.assertEqual(g['runs'][1]['summary']['retries']['total'],1)
        self.assertEqual(g['pairs'][0]['recoveries'],['ack'])
        self.assertEqual(g['pairs'][0]['nontriggered_drift'],[])
        env=p.read(on/'env.json');env['extra']='changed';write(on/'env.json',env)
        self.assertIn('双臂环境不匹配',p.render(p.audit(self.runs)))
        env[p.FLAG]='0'; write(on/'env.json',env)
        self.assertIn('开关、重试',p.render(p.audit(self.runs)))

    def test_pcm_time_text_and_duplicate(self):
        root=self.make('fallback','Off'); path=root/'results.json'; data=p.read(path)
        data['rows'][0]['sha256']='0'*64
        data['rows'][1]['arrivals_ms']=[999]
        write(path,data)
        g=batch(p.audit(self.runs),'fallback')
        self.assertEqual(g['runs'][0]['summary']['valid'],22)
        data['texts']['ack']='改写';write(path,data)
        self.assertIn('语料、顺序',p.render(p.audit(self.runs)))
        data['texts']['ack']=p.base.clause_eval.dev['ack']; data['rows'].append(data['rows'][0]);write(path,data)
        self.assertIn('重复、乱序',p.render(p.audit(self.runs)))

    def test_readback_integrity(self):
        root=p.ROOT/'runs'; idx=p.base.rb.readbacks([root/'rbMandarin'],[])
        idx['langA','ack_0']*=2
        idx['langA','name_0'][0][1]['pcm_sha256']='invalid'
        idx['langA','confirm_0'][0][1]['chunks'][0]['asr_input_sha256']='invalid'
        rows=p.load(root/'langA','lang','lang',idx)['rows']
        self.assertEqual([r['rb_status'] for r in rows[:3]],['ambiguous','mismatch','mismatch'])
        self.assertTrue(all(r['literal_score'] is None for r in rows[:3]))

    def test_empty_gateway_is_known_silence_not_a_packet(self):
        root=self.make('holdout','B')
        path=root/'results.json'; data=p.read(path); rec=data['rows'][0]
        pcm=root/'pcm'/(rec['key']+'_0.pcm'); pcm.write_bytes(b'')
        for k in list(p.base.tts_probe.METRICS)+['rms','clip_fraction']:
            if k!='total_ms': rec[k]=None
        rec.update(samples=0,active_ms=0,audio_ms=0,packet_samples=[],arrivals_ms=[],sha256=p.digest(pcm))
        write(path,data)
        result=batch(p.audit(self.runs),'holdout')['runs'][0]
        self.assertEqual(result['summary']['empty']['total'],1)
        self.assertEqual(result['summary']['timing']['all']['audio_n'],47)
        self.assertEqual(result['summary']['latency']['first_ms']['n'],47)
        self.assertEqual(result['rows'][0]['score_basis'],'empty_pcm_deletion')
        self.assertEqual(result['summary']['quality'],{})

    def test_absent_and_no_overwrite(self):
        d=p.audit(self.runs)
        self.assertFalse(any(g['pairs'] for g in d['batches']))
        with patch.object(p,'HERE',self.runs):
            p.save(d,'new')
            with self.assertRaises(FileExistsError):p.save(d,'new')
            with self.assertRaises(ValueError):p.save(d,'../other')


if __name__=='__main__':
    unittest.main(verbosity=2)
