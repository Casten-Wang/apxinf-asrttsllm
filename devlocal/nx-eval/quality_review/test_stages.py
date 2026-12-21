"""Offline population, timing and export regression for stages.py."""
import copy
import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(ROOT))
import stages
import voice_report


def collect(*names):
    return voice_report.collect([(n,ROOT/'runs'/n) for n in names],ROOT/'catalog.json',None,0,0)[1]


def select(rows, **where):
    result=[r for r in rows if all(r.get(k)==v for k,v in where.items())]
    if len(result)!=1:
        raise AssertionError((where,len(result)))
    return result[0]


class Attribution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tables=collect('fitB03','fitZP04','refB-common','refB-controls')
        cls.built=stages.build(cls.tables)

    def test_all_scopes_show_strict_even_if_empty(self):
        b=self.built
        summary=select(b['stage_change'],candidate='fitZP04')
        self.assertEqual((summary['union'],summary['eligible_n'],summary['n'],summary['strict_n'],summary['strict_model_n']), (7,3,3,1,1))
        self.assertEqual(summary['different_reply_n'],2)
        self.assertEqual((summary['strict_model_clauses_known_n'],summary['strict_model_same_clauses_n']), (1,0))
        self.assertEqual(select(b['stage_change'],candidate='refB-common')['strict_model_same_clauses_n'],3)
        strict=select(b['stage_pairs'],candidate='fitZP04',strict=True)
        self.assertEqual(strict['id'],'w00_weather')
        self.assertAlmostEqual(strict['web_sustained_ms'],43.10)
        self.assertAlmostEqual(sum(strict[k] for k in stages.CLIENT[:3]),strict['web_sustained_ms'])
        for metric in stages.CLIENT+stages.SERVER:
            delta=select(b['stage_deltas'],candidate='fitZP04',scope='all',subset='strict',metric=metric)
            self.assertEqual(delta['subset_n'],1)
            self.assertEqual(delta['n'],int(metric in strict))
            self.assertEqual(delta.get('p50'),strict.get(metric))
            self.assertEqual(summary['strict_'+metric].get('mean'),strict.get(metric))
        turns=select(b['stage_scopes'],candidate='fitZP04',scope='group/s1')
        self.assertEqual((turns['union'],turns['n'],turns['strict_n']), (4,0,0))
        self.assertEqual(turns['exclusions'], {'baseline_missing':4})
        self.assertEqual(select(b['stage_change'],candidate='refB-controls')['n'],0)
        self.assertEqual(select(b['stage_change'],candidate='refB-common')['strict_n'],3)
        self.assertTrue(all(r['n']==0 and 'p50' not in r for r in b['stage_deltas'] if r['candidate']=='refB-controls'))
        self.assertFalse(any(r['id'] in ('s1_t01','s1_t02') for r in b['stage_exclusions']))

    def test_unavailable_sustained_clock_excludes_stage_only(self):
        t=copy.deepcopy(self.tables)
        r=select(t['rows'],label='fitZP04',id='w00_weather')
        r['web_sustained_ms']=None
        b=stages.build(t)
        s=select(b['stage_change'],candidate='fitZP04')
        self.assertEqual((s['eligible_n'],s['n'],s['strict_n']), (3,2,0))
        excluded=select(b['stage_exclusions'],candidate='fitZP04',id='w00_weather')
        self.assertEqual(excluded['excluded'],['candidate_missing_clock'])
        self.assertNotIn('web_sustained_ms',excluded)
        self.assertEqual(s['strict_web_sustained_ms'],{'n':0})

    def test_bad_or_missing_duration_omits_both_weighted_sums(self):
        t=copy.deepcopy(self.tables)
        for r,duration in zip((r for r in t['rows'] if r['label']=='fitB03'), (None,0,-1)):
            r['audio_ms']=duration
        b=stages.build(t)
        g=select(b['stage_groups'],label='fitB03',scope='all')
        self.assertEqual((g['usable'],g['web_sustained_ms_n'],g['audio_ms_n'],g['stall_rate_n']), (3,3,0,0))
        self.assertEqual((g['stall_rate_pcm_ms'],g['stall_rate_underrun_ms']), (0,0))
        self.assertIsNone(g['stall_ms_per_pcm_second'])
        self.assertEqual(select(b['stage_change'],candidate='fitZP04')['audio_ms'],{'n':0})

    def test_identical_reply_alone_does_not_control_for_asr_or_path(self):
        t=copy.deepcopy(self.tables)
        # Change only the observed matching flags and local evidence on copies.
        pair=select(t['pairs'],candidate='refB-common',id='n02_short_command')
        pair['same_asr']=False
        original=stages.reply_path
        def route(raw):
            if raw['id']=='w00_weather' and raw['metrics'].get('seq')==1:
                return 'local'
            return original(raw)
        with patch.object(stages,'reply_path',side_effect=route):
            b=stages.build(t)
        s=select(b['stage_change'],candidate='refB-common')
        self.assertEqual((s['identical_reply'],s['strict_n'],s['strict_model_n']), (3,2,1))
        self.assertEqual(s['strict_local_n'],1)
        self.assertEqual(s['strict_llm_ttft_ms']['n'],1)
        self.assertEqual(s['strict_web_sustained_ms']['n'],2)
        local=select(b['stage_pairs'],candidate='refB-common',id='w00_weather')
        self.assertNotIn('llm_ttft_ms',local)
        self.assertTrue(local['strict'] and not local['strict_model'])

    def test_model_legacy_and_local_path_evidence(self):
        self.assertEqual(stages.reply_path({}),'unknown')
        self.assertEqual(stages.reply_path({'metrics':{'llm_ttft_ms':12}}),'model')
        events=[[1,{'type':'llm_delta','delta':'回答'}]]
        self.assertEqual(stages.reply_path({'events':events}),'model')
        for mark in ({'reply_source':'local_no_tool'}, {'llm_generated':False}):
            self.assertEqual(stages.reply_path({'events':events,'metrics':mark}),'local')
            self.assertEqual(stages.reply_path({'events':events+[[2,dict(type='llm_final',metrics=mark)]]}),'local')

    def test_legacy_no_metadata_and_incomplete_clause_timings(self):
        r=select(self.tables['rows'],label='fitB03',id='w00_weather')
        raw=json.loads((Path(r['source_path'])/'voice.jsonl').read_text().splitlines()[r['source_line']-1])
        clauses=[e for _,e in raw['events'] if e['type']=='tts_clause']
        for c in clauses:
            c.pop('tail_cut',None)
            c.pop('attempts',None)
        full=stages.decompose(r,raw)
        g=stages.summarize([full])
        self.assertEqual((g['usable'],g['tail_cut_known_n'],g['retry_known_n'],g['tts_work_ms_n']), (1,0,0,1))
        raw['events']=[(t,e) for t,e in raw['events'] if e is not clauses[0]]
        partial=stages.decompose(r,raw)
        self.assertTrue(partial['measured'])
        self.assertFalse(partial['clauses_complete'])
        for k in ('tts_work_ms','first_tts_total_ms','first_audio_len_ms','clause_text_sha256'):
            self.assertIsNone(partial.get(k))

    def test_local_transition_keeps_timing_and_excludes_model_only_subset(self):
        p=select(self.tables['pairs'],candidate='fitZP04',id='w00_weather')
        idx={}
        for side in ('baseline','candidate'):
            s=select(self.built['stages'],label=p[side],id=p['id']).copy()
            if side=='candidate':
                s.update(reply_path='local',local=True,llm_ttft_ms=None)
            idx[s['label'],s['batch'],s['line']]=s
        row=stages.compare(p,idx)
        self.assertTrue(row['strict'] and row['path_changed'] and row['any_local'])
        self.assertFalse(row['strict_model'])
        self.assertNotIn('llm_ttft_ms',row)
        self.assertAlmostEqual(row['web_sustained_ms'],43.10)

    def test_history_changes_exclude_later_identical_turns(self):
        raw=collect('fitZP04')['rows']
        left=copy.deepcopy(raw)
        right=copy.deepcopy(raw)
        for r in right:r.update(label='modified',run='modified')
        select(right,id='s1_t03')['history_sha256']='0'*64
        pairs=[dict(batch='single',**p) for p in stages.assess.pairs(left,right)]
        b=stages.build(dict(rows=left+right,pairs=pairs))
        reason=select(b['stage_exclusions'],id='s1_t03')['excluded']
        self.assertIn('history_mismatch',reason)
        turns=select(b['stage_scopes'],scope='group/s1')
        self.assertEqual((turns['union'],turns['n'],turns['strict_n']), (4,3,3))

    def test_cli_exports_numeric_deltas_and_audit_counts(self):
        with tempfile.TemporaryDirectory(dir=HERE) as tmp:
            out=Path(tmp)
            args=['stages.py','--out',tmp,'B=runs/fitB03','Z=runs/fitZP04']
            with patch.object(sys,'argv',args), patch('builtins.print'):
                stages.main()
            summary=json.loads((out/'summary.json').read_text())
            self.assertIn('stages',summary['method'])
            self.assertEqual(select(summary['stage_scopes'],scope='all')['strict_n'],1)
            with (out/'stage_deltas.csv').open(encoding='utf-8-sig') as f:
                r=select(csv.DictReader(f),scope='all',subset='strict_model',metric='web_sustained_ms')
                self.assertEqual(r['n'],'1')
                self.assertAlmostEqual(float(r['mean']),43.10)
            with (out/'stage_exclusions.csv').open(encoding='utf-8-sig') as f:
                self.assertEqual(len(list(csv.DictReader(f))),4)


if __name__=='__main__':
    unittest.main()
