"""Offline synthetic edge tests and deterministic reconciliation of the archived six batches."""
import copy
import json
import unittest
import numpy as np
import flow_audit as f


class Queue(unittest.TestCase):
    def test_intervals(self):
        self.assertEqual(f.split_delay(100,90,80),(0,0,0))
        self.assertEqual(f.split_delay(100,100,90),(0,0,0))
        self.assertEqual(f.split_delay(100,160,90),(0,60,20))
        self.assertEqual(f.split_delay(100,160,115),(15,45,20))

    def test_silence_is_not_starvation(self):
        h=np.array([0,240,720,14400])
        a=f.quiet(h,[(0,14640,20)])
        self.assertEqual((a['max_pcm_ms'],a['max_web_ms'],a['gap_sum_ms']),(560,560,0))
        b=f.quiet(h,[(0,600,20),(600,960,245),(960,14640,300)])
        self.assertEqual((b['max_pcm_ms'],b['max_web_ms'],b['gap_sum_ms']),(560,600,240))
        self.assertEqual(f.quiet(np.array([0]),[(0,240,20)])['max_web_ms'],0)

    def test_bounds_reject_corruption(self):
        row=json.loads((f.ROOT/'runs'/f.BASE[-1]/'voice.jsonl').read_text().splitlines()[0])
        self.assertEqual(len(f.bounds(row)[1]),2)
        for what in ('bytes','epoch','clock','clause'):
            x=copy.deepcopy(row)
            if what=='bytes': x['timeline'][0][-1]+=2
            elif what=='epoch': x['timeline'][0][1]+=1
            elif what=='clock': x['timeline'][1][0]=-1
            else:next(c for _,c in x['events'] if c['type']=='tts_clause')['clause_idx']+=1
            with self.assertRaises(ValueError):f.bounds(x)

    def test_snapshot(self):
        data=json.loads((f.HERE/'flow/audit.json').read_text())
        expected=[(25,15847.24,14,3),(10,3825.93,6,2),(10,3086.69,6,2),(9,1183.24,1,0),(7,1781.62,8,0),(4,301.40,0,0)]
        for name,(n,ms,retry,cut) in zip(f.BASE,expected):
            run=f.audit(name);s=run['summary']
            self.assertEqual(f.rounded(run),data['runs'][name])
            self.assertEqual((s['turns'],round(s['underrun_ms'],2),run['aligned_onset_retries'],s['tail_cuts']),(n,ms,retry,cut))
            self.assertEqual(s['pcm_gt500'],0)
            self.assertEqual(s['outside_ms'],0)
            self.assertEqual(s['unknown_boundary_ms'],0)
        self.assertEqual(data['runs'][f.BASE[0]]['strict']['turns'],24)
        edge=data['runs'][f.BASE[-1]]['rows'][0]['edges'][0]
        self.assertEqual((edge['previous_reserve_ms'],edge['next_packet_wait_ms'],edge['gap_ms']),(437.86,719.26,301.4))

    def test_matching(self):
        data=json.loads((f.HERE/'flow/audit.json').read_text())['runs']
        def pairs(a,b):
            x,y=({r['id']:r for r in data[k]['rows']} for k in (a,b))
            return [(x[i],y[i]) for i in x.keys() & y.keys() if all(x[i][k]==y[i][k] for k in ('eos','group','input_sha256','asr'))]
        js=pairs('devJS','devJS23');self.assertEqual(len(js),10)
        self.assertTrue(all(a['reply']==b['reply'] and a['pcm_sha256']!=b['pcm_sha256'] for a,b in js))
        z=pairs('fitZP04','devZ23');self.assertEqual(len(z),3)
        self.assertTrue(all(a['reply']!=b['reply'] for a,b in z))
        cap=pairs('fitZP04',f.BASE[-1]);self.assertEqual(len(cap),3)
        self.assertEqual({a['id'] for a,b in cap if a['pcm_sha256']==b['pcm_sha256'] and a['reply']==b['reply']},{'w00_weather','w03_fruits'})


if __name__=='__main__':unittest.main()
