"""Read C11 originals, mutate memory or temporary copies inside this directory only."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import shutil
import tempfile
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audit_ack as audit

RUNS = audit.ROOT/'runs'


def get_raw(kind='voice', key='p_stop'):
    path = RUNS/audit.BASE[kind]/(kind+'.jsonl')
    return next(r for r in map(json.loads,path.read_bytes().splitlines()) if r['id']==key)


def examine(raw, warm=False, folder=None):
    kind = 'voice' if 'tag' in raw else 'recovery'
    folder = folder or RUNS/audit.BASE[kind]
    data = audit.source.check(raw,folder,kind,raw['id'],1,{})
    return audit.inspect(folder,kind,raw,data,warm)


def fake_replay(raw, delay=360):
    # Only a fixture for receiver event/hold consistency. No claim of a measured speedup.
    rec = 'tag' not in raw
    for item in raw['events']:
        e = item if rec else item[1]
        if e.get('epoch') != 3:
            continue
        if e['type']=='tts_clause':
            e[audit.REPLAY] = True
        if e['type']=='llm_final':
            e['metrics'].update({audit.REPLAY:True,audit.HOLD:delay})
            if not rec:
                raw['metrics'] = e['metrics']
        if e['type']=='llm_final' or e.get('state')=='idle':
            if rec:
                e['at_ms'] += delay
                raw['response']['final_ms' if e['type']=='llm_final' else 'idle_ms'] += delay
            else:
                item[0] += delay
    return raw


class Audit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = {k:audit.read(RUNS/n,k,False) for k,n in audit.BASE.items()}

    def test_base(self):
        for k,b in self.base.items():
            self.assertTrue(b['ready'],b['errors'])
            rows = b['rows']
            self.assertEqual(set(rows),set(audit.ir.EXPECTED[k]))
            self.assertEqual([x for x,r in rows.items() if r['issues']],
                             [] if k=='recovery' else ['noise_babble_m18dbfs_3s'])
            self.assertTrue(all(rows[x]['cut'] for x in audit.POS))
            self.assertTrue(all(r['stale_packets']==r['stale_bytes']==r['stale_text']==0 for r in rows.values() if r['cut']))
            self.assertEqual(sum(bool(r['idle']) for r in rows.values()),8)
            for x in audit.ACK:
                ack = rows[x]['ack']
                self.assertEqual(ack['pcm_sha256'],audit.PCM_REF)
                self.assertEqual(ack['pcm_bytes'],22320)
                self.assertIsNone(ack['replay'])
                self.assertIsNone(ack['hold_ms'])
            if k=='recovery':
                self.assertTrue(all(r['follow'] and r['drain_ms']>=200 for r in rows.values()))
            else:
                self.assertTrue(all('follow' not in r for r in rows.values()))
                self.assertIsNone(rows['p_switch_weather']['idle'])

    def test_separate_clocks(self):
        for k,cut,first,lead in [('recovery',569.29,1163.78,50),('voice',503.45,1116.13,30)]:
            r=self.base[k]['rows']['p_stop']
            self.assertAlmostEqual(r['cut_ms'],cut,2)
            self.assertAlmostEqual(r['ack']['end_to_voice_ms'],first,2)
            self.assertAlmostEqual(r['ack']['pcm_to_voice_ms'],lead,2)
        self.assertNotEqual(get_raw()['voice_ms'],self.base['voice']['rows']['p_stop']['ack']['voice_ms'])

    def test_synthetic_pair(self):
        for k,b in self.base.items():
            trial = deepcopy(b)
            for key in audit.ACK:
                r = examine(fake_replay(get_raw(k,key)),True)
                self.assertFalse(r['errors'] or r['issues'],r)
                self.assertEqual(r['ack']['hold_ms'],360)
                trial['rows'][key] = r
            diff = audit.paired(b,trial,k)
            self.assertTrue(diff['complete'])
            self.assertEqual(diff['pairs']['echo']['state'],'dynamic_echo')
            self.assertEqual(diff['paired_delta_ms']['cut_ms']['n'],4)
            self.assertEqual(diff['paired_delta_ms']['end_to_voice_ms'],dict(n=3,median=0))
            self.assertAlmostEqual(diff['paired_delta_ms']['idle_minus_end_ms']['median'],360)

    def test_missing_markers(self):
        self.assertIn('missing_or_inconsistent_replay',examine(get_raw(),True)['errors'])
        r = fake_replay(get_raw())
        del r['metrics'][audit.HOLD]
        self.assertIn('missing_or_inconsistent_hold',examine(r,True)['errors'])
        r['metrics'][audit.HOLD]=550
        self.assertIn('missing_or_inconsistent_hold',examine(r,True)['errors'])
        r['metrics'][audit.REPLAY]=False
        self.assertIn('missing_or_inconsistent_replay',examine(r,True)['errors'])

    def test_replay_miss(self):
        raw = get_raw()
        for _,e in raw['events']:
            if e['epoch']==3 and e['type']=='tts_clause':
                e[audit.REPLAY]=False
            if e['epoch']==3 and e['type']=='llm_final':
                e['metrics'][audit.REPLAY]=False
                raw['metrics']=e['metrics']
        r=examine(raw,True)
        self.assertFalse(r['errors'])
        self.assertIn('replay_miss',r['issues'])
        self.assertFalse(r['ack']['replay'])
        self.assertIsNone(r['ack']['hold_ms'])

    def test_wrong_epoch_and_switch(self):
        for key in ('p_switch_weather','b_haode','echo','noise_babble_m18dbfs_3s'):
            raw=get_raw(key=key)
            raw['events'][-1][1][audit.REPLAY]=True
            self.assertIn('unexpected_ack',examine(raw,True)['issues'])
        raw=fake_replay(get_raw('recovery'))
        raw['events'][-1]['reply_source']='local_barge'
        self.assertIn('unexpected_ack',examine(raw,True)['issues'])

    def test_early_idle_and_missing_idle(self):
        self.assertIn('early_idle',examine(fake_replay(get_raw(),20),True)['issues'])
        raw=get_raw()
        raw['events']=[item for item in raw['events'] if item[1].get('state')!='idle']
        r=examine(raw)
        self.assertIn('missing_idle',r['errors'])
        self.assertNotIn('ack',r)
        self.assertTrue(r['cut_valid'])

    def test_follow_requires_trace(self):
        for change in ('remove_idle','missing_input','bad_onset','no_attempt'):
            r=get_raw('recovery')
            if change=='remove_idle':
                r['events']=[e for e in r['events'] if not(e['epoch']==4 and e.get('state')=='idle')]
            if change=='missing_input':
                del r['input_hashes']['w00_weather']
            if change=='bad_onset':
                r['follow']['onset_ms']+=5
            if change=='no_attempt':
                r['follow_attempted']=False
            row=examine(r)
            self.assertTrue(row['errors'],change)
            self.assertFalse(row.get('follow'))

    def test_stale_packet_and_stale_text(self):
        raw=get_raw()
        # Move one story packet to just after the cut without changing byte offsets.
        story=[p for p in raw['timeline'] if p[1]==1]
        cut=next(t for t,e in raw['events'] if e['type']=='barge_in')
        story[-1][0]=cut+5
        raw['stale']=1
        raw['events'].append([cut+6,{'type':'llm_delta','epoch':1,'delta':'旧'}])
        raw['events'].sort(key=lambda item:item[0])
        row=examine(raw)
        self.assertEqual((row['stale_packets'],row['stale_bytes'],row['stale_text']),(1,story[-1][2],1))
        self.assertIn('stale_after_cut',row['issues'])
        raw['stale']=0
        self.assertIn('stale_count',examine(raw)['errors'])

    def test_mixed_wav_and_truncation(self):
        raw=get_raw()
        name=raw['tag']+'.wav'
        with tempfile.TemporaryDirectory(dir=audit.HERE) as tmp:
            folder=Path(tmp)
            self.assertTrue(examine(raw,folder=folder)['errors'])
            data=bytearray((RUNS/audit.BASE['voice']/name).read_bytes())
            data[-1]^=1
            (folder/name).write_bytes(data)
            self.assertIn('pcm_changed',examine(raw,folder=folder)['issues'])
            (folder/name).write_bytes(data[:-2])
            self.assertTrue(examine(raw,folder=folder)['errors'])

    def test_forged_onset_and_bad_timeline(self):
        raw=get_raw('recovery')
        raw['response']['onset_ms']+=1
        self.assertIn('response_onset_ms',examine(raw)['errors'])
        raw=get_raw()
        raw['epoch_playback']['3']['timeline'][-1][2]-=2
        self.assertIn('epoch_timeline',examine(raw)['errors'])

    def test_unmatched_data(self):
        b=self.base['recovery']
        t=deepcopy(b)
        t['rows']['p_stop']['follow_input']='changed'
        comparison=audit.paired(b,t,'recovery')
        self.assertFalse(comparison['complete'])
        self.assertEqual(comparison['pairs']['p_stop']['state'],'unmatched')
        self.assertNotIn('end_to_voice_ms',comparison['paired_delta_ms'])

    def test_missing_duplicate_and_wrong_version(self):
        p=RUNS/audit.BASE['voice']
        self.assertFalse(audit.read(p,'voice',True)['ready'])
        with tempfile.TemporaryDirectory(dir=audit.HERE) as tmp:
            folder=Path(tmp)
            for name in ('env.json','invocation.json','sha.json'):
                shutil.copyfile(p/name,folder/name)
            raw=get_raw()
            (folder/'voice.jsonl').write_text((json.dumps(raw)+'\n')*2)
            out=audit.read(folder,'voice',False)
            self.assertIn('duplicate:p_stop',out['errors'])
            self.assertIn('missing:p_cancel',out['errors'])
            self.assertFalse(out['ready'])
            self.assertFalse(out['rows'])
            (folder/'sha.json').unlink()
            self.assertIn('missing_metadata_or_collector',audit.read(folder,'voice',False)['errors'])

    def test_missing_strict(self):
        out=StringIO()
        with redirect_stdout(out):
            rc=audit.main(['--strict','--json','--barge','missing_ack_test_barge','--recovery','missing_ack_test_recovery'])
        self.assertEqual(rc,2)
        for b in json.loads(out.getvalue()).values():
            self.assertFalse(b['complete'])
            self.assertFalse(b['paired_delta_ms'])
            self.assertEqual(b['trial']['errors'],['missing_archive'])


if __name__=='__main__':
    unittest.main(verbosity=2)
