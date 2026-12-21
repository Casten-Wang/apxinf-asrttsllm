"""python3 -B -W error final43/codec_test.py. No service or file writes."""
import copy
import unittest
from unittest.mock import patch
import numpy as np
import codec_audit as c


class Offline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data,_=c.audit(True)
        cls.rows=cls.data['groups']['clause33F32']['rows']

    def test_registered_baselines(self):
        ref=c.load(c.P('reports/sound42/rows.json'))
        for folder,label in zip(c.ARMS['F32'],['直连F32','网关F32']):
            rows=self.data['groups'][folder]['rows'];self.assertEqual(len(rows),48)
            self.assertEqual(len(ref[label]),48)
            for row,r in zip(rows,ref[label]):
                for x,y in [('key','id'),('text','text'),('sha256','sha'),('eligible','eligible'),
                            ('exact','exact'),('fast','fast'),('onset_ms','onset'),('max_gap_ms','max_gap'),
                            ('total_ms','total'),('heard','heard'),('peak_lsb','peak'),('active_ms','speech_ms')]:
                    self.assertEqual(row[x],r[y],(folder,r['id'],x))

    def test_no_d43_assumption(self):
        self.assertEqual(self.data['status'],'F32_only');self.assertFalse(self.data['comparisons'])
        folders=self.data['groups'];d=folders['hold33F32']['summary'];g=folders['clause33F32']['summary']
        self.assertEqual((d['eligible'],d['silent'],d['worker']['no_eos']),(39,6,9))
        self.assertEqual((g['eligible'],g['retried'],g['retries'],g['worker']['broken_pipe']),(48,11,18,4))
        self.assertIn('仅核对 F32',c.markdown(self.data))
        with patch.object(c.P,'is_dir',return_value=False),self.assertRaisesRegex(FileNotFoundError,'rb43D'):
            c.check_inputs(False)

    def test_full_last_window_and_exclusive_end(self):
        def measure(cut,n=720):
            return c.windows(np.full(n,4000,dtype='<i2'),dict(arrivals_ms=[10,100],packet_samples=[cut,n-cut]))
        self.assertIsNone(measure(700)['onset_ms'])
        self.assertGreater(measure(700)['max_gap_ms'],0)
        self.assertEqual(measure(720,721)['onset_ms'],30)
        self.assertEqual(measure(720,721)['max_gap_ms'],0)
        self.assertIsNone(measure(100,719)['onset_ms'])

    def test_one_lsb_and_boundary(self):
        x=np.array([0,0,0,0],dtype='<i2');y=x.copy();y[2]=1
        z=c.waveform(x,y,[2,2],[2,2]);self.assertEqual(z['changed_samples'],1)
        self.assertEqual(z['rms_error_lsb'],.5);self.assertEqual(z['max_step_increase_lsb'],1)
        self.assertEqual(z['changed_steps'][0]['sample'],2)
        y[1]=-32768;y[2]=32767
        self.assertEqual(c.waveform(x,y,[2,2],[2,2])['max_step_increase_lsb'],65535)

    def test_changed_layout_and_length(self):
        x=np.arange(6,dtype='<i2');z=c.waveform(x,x,[2,2,2],[3,1,2]);self.assertEqual(z['shared_boundaries'],1)
        self.assertEqual(z['added_boundaries'],[3]);self.assertEqual(z['removed_boundaries'],[2]);self.assertFalse(z['changed_steps'])
        z=c.waveform(x,x[:5],[2,2,2],[2,3]);self.assertEqual(z['sample_delta'],-1);self.assertNotIn('peak_error_lsb',z)

    def test_no_silent_repair(self):
        altered=copy.deepcopy(self.rows);altered[1]['text']='changed'
        with self.assertRaisesRegex(ValueError,'输入配对'):c.compare(self.rows,altered)
        with self.assertRaisesRegex(ValueError,'数量'):c.compare(self.rows,altered[:-1])
        p=c.P('runs/clause33F32');source=c.load(p/'results.json');r=source['rows'][0];r['sha256']='0'*64
        with self.assertRaisesRegex(ValueError,'SHA256'):c.a.validate(c.P(self.rows[0]['pcm']),r)
        r['gateway']['candidates'].reverse()
        with self.assertRaisesRegex(ValueError,'候选'):c.attempts(p,source,c.load(p/'env.json'),False)

    def test_identity_and_failure_transition(self):
        same=c.compare(self.rows,self.rows);self.assertEqual(same['pcm_equal'],48)
        self.assertEqual(same['changed_steps'],0);self.assertEqual(same['all_eligible_delta_ms']['onset_ms'],[0,0])
        altered=copy.deepcopy(self.rows);altered[0].update(eligible=False,complete=False,tail_cut=True)
        z=c.compare(self.rows,altered);self.assertEqual(z['both'],47)
        self.assertEqual(z['transitions']['eligible']['lost'],[self.rows[0]['key']]);self.assertEqual(z['changed']['tail_cut'],[self.rows[0]['key']])
        mock=dict(self.data,status='paired',comparisons={'holdout':z});self.assertIn('尾帧',c.markdown(mock));c.dumps(mock)

    def test_wrong_source_and_library(self):
        for key in ['guard.py','lib']:
            def read(p):
                import json
                value=json.loads(p.read_bytes())
                if p.name=='sha.json':
                    target=next(k for k in value if k.endswith('/guard.py' if key=='guard.py' else '/libs/tts/apxinf_py.so'))
                    value[target]='0'*64
                return value
            with patch.object(c,'load',read),self.assertRaisesRegex(ValueError,'源码不符|动态库不符'):
                c.audit_run('hold33F32','F32','tts/thermal.py direct',set())


if __name__=='__main__':unittest.main()
