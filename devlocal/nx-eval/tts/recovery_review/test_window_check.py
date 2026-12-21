"""No model, SSH, live requests, or writes to input paths."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
import window_check as c


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.data=asyncio.run(c.evaluate())

    def test_config_and_runtime(self):
        profiles=[self.data['profiles'][k] for k in c.ARMS]
        self.assertEqual([r['window'] for r in profiles],[3,3,3]);self.assertEqual([r['shared'] for r in profiles],[48,28,48])
        self.assertEqual(len({r['tts_binary'] for r in profiles}),1)
        self.assertEqual(profiles[0]['graphs'][-1][-1]-profiles[1]['graphs'][-1][-1],240*1024*1024)
        self.assertEqual(self.data['profiles']['langA']['window'],16)
        self.assertNotEqual(self.data['profiles']['langA']['tts_binary'],self.data['profiles']['langB']['tts_binary'])

    def test_comparable_pairs(self):
        v=self.data['voice'];self.assertEqual(len(v['pairs']),10)
        self.assertEqual(sum(q['ds_same_reply'] for q in v['pairs'].values()),1)
        self.assertFalse(any(q['ds_same_clauses'] for q in v['pairs'].values()))
        for n in ('devJS','devJS23'):
            a=v['arms'][n];self.assertEqual(a['summary']['audio_ms'],72675)
            self.assertEqual((a['worker']['attempts'],a['worker']['complete'],a['worker']['frames']),(46,38,973))
            self.assertEqual(a['summary']['cut'],['w03_fruits','n04_q_pause350'])
            self.assertEqual(len(a['interrupt']),10)
        self.assertTrue(all(q['pcm']['equal_length'] and not q['pcm']['identical'] for q in v['pairs'].values()))
        self.assertAlmostEqual(sum(q['delta']['web_underrun_ms'] for q in v['pairs'].values()),-739.24)
        self.assertAlmostEqual(sum(q['delta']['web_voice_ms'] for q in v['pairs'].values()),-1.46)

    def test_direct_paths(self):
        group=self.data['pairs']['langB-langT23'];self.assertEqual(len(group),24)
        self.assertTrue(all(q['same_sizes'] and not q['changed'] for q in group.values()))
        self.assertEqual([(k,q['audio_changes']) for k,q in group.items() if q['audio_changes']],[('list_0',{'active_ms':[3130,3140]})])
        self.assertEqual(sum(q['pcm']['identical'] for q in group.values()),3)
        for n in ('langB','langT23'):
            a=self.data['cadence'][n];self.assertEqual((a['active'],a['changed']),(20,19))
            self.assertTrue(all(q['original'] in (0,None) for q in a['rows'].values()))

    def test_no_early_audio(self):
        raw=c.z.tone(60);r=c.repacket(raw,[480,480,480],[10,60,80],[240,480,720])
        self.assertEqual(r['web_packets'],[[10,240],[60,480],[80,720]])
        self.assertEqual(r['pcm_sha256'],c.z.digest(raw))
        for sizes,times,target in [([480]*3,[1,3,2],[720,720]),([480]*3,[1,2,3],[720]),([480]*3,[1,2],[1440])]:
            with self.assertRaises(ValueError):c.repacket(raw,sizes,times,target)

    def test_audio_outlier(self):
        a=c.z.tone(50);b=c.z.tone(50,.02)
        self.assertAlmostEqual(c.compare(a,b)['snr_db'],6.02,places=2)
        self.assertEqual(c.compare(a,a)['first_diff_ms'],None)
        self.assertFalse(c.compare(a,b[:-2])['equal_length'])
        self.assertEqual(c.compare(bytes(480),bytes(480))['snr_db'],None)

    def test_holdout_guard(self):
        with tempfile.TemporaryDirectory(dir=c.l.HERE) as tmp:
            p=Path(tmp);self.assertEqual(c.hold_state(p),'unavailable')
            def write(name,value):(p/name).write_text(json.dumps(value,ensure_ascii=False))
            write('results.json',dict(attempts=[]));self.assertEqual(c.hold_state(p),'unfinished')
            data=c.heldout.frozen();texts=c.heldout.mapping(data,'text');pin=c.heldout.PIN
            (p/'plan.json').write_bytes(c.heldout.encode(data));write('heldout.json',dict(plan_sha256=pin))
            write('references.json',c.heldout.mapping(data,'spoken'));rows=[dict(key=k,sha256=str(i)) for i,k in enumerate(texts)]
            t=dict(plan_sha256=pin,rounds=1,attempts=[dict(r,status='captured') for r in rows],texts=texts,rows=rows)
            write('results.json',t);self.assertEqual(c.hold_state(p),'missing evidence')
            for f in ('tts.log','sha.json','env.json','invocation.json'):write(f,{})
            self.assertEqual(c.hold_state(p),'available')
            bad=deepcopy(t);bad['attempts'][0]['sha256']='mismatch';write('results.json',bad)
            with self.assertRaises(ValueError):c.hold_state(p)
            write('results.json',t);write('plan.json',dict(data,rounds=2))
            with self.assertRaises(ValueError):c.hold_state(p)


if __name__=='__main__':unittest.main()
