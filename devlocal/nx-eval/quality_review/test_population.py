"""Offline characterization of current population choices. Risk tests capture existing behavior.

Run from nx-eval with python3 -B -m unittest discover -s quality_review -v.
Only the copied JSON metadata changes in counterexamples. Audio stays identical.
"""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
import stages
import voice_report as report

CATALOG = ROOT / 'catalog.json'
CASES = {c['id']: c for c in json.loads(CATALOG.read_text())}
RUNS = ROOT / 'runs'
DEV = RUNS / 'fitZP04'
CONTROLS = RUNS / 'refB-controls'


def load(folder, kind='voice'):
    return [json.loads(line) for line in (folder / (kind + '.jsonl')).read_text().splitlines() if line.strip()]


def collect(*spec):
    return report.collect(spec, CATALOG, None, 0, 0)[1]


def row(rows, name):
    return next(r for r in rows if r['id'] == name)


def change_reply(record, text):
    record['reply'] = text
    for _, event in record['events']:
        if event['type'] == 'llm_final':
            event['text'] = text


class Population(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tables = collect(('B', RUNS / 'fitB03'), ('Z', DEV), ('common', RUNS / 'refB-common'),
                             ('controls', CONTROLS), ('recovery', RUNS / 'refB-recovery'),
                             ('wire', RUNS / 'refB-wire'))
        cls.staged = stages.build(cls.tables)
        cls.coverage = {c['label']: c for c in cls.tables['coverage']}
        cls.groups = {(c['label'], c['scope']): c for c in cls.staged['stage_groups']}

    def copy_and_score(self, src, records):
        temp = tempfile.TemporaryDirectory(dir=HERE)
        self.addCleanup(temp.cleanup)
        dest = Path(temp.name)
        shutil.copyfile(src / 'invocation.json', dest / 'invocation.json')
        for r in records:
            wav = src / (r['tag'] + '.wav')
            shutil.copyfile(wav, dest / wav.name)
        (dest / 'voice.jsonl').write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in records))
        return collect(('original', src), ('changed', dest))

    def followups(self, records):
        result = self.copy_and_score(DEV, records)
        pairs = [p for p in result['pairs'] if p['context'] and not p['warmup']]
        self.assertEqual({p['id'] for p in pairs}, {f's1_t0{i}' for i in range(3, 7)})
        return pairs, [r for r in result['rows'] if r['label'] == 'changed']

    def test_fit_comparison_has_three_pairs_and_one_identical_answer(self):
        self.assertEqual(self.coverage['Z']['received'], 9)
        self.assertEqual([self.groups[k]['usable'] for k in [('B','all'), ('Z','all'), ('Z','setup')]], [3, 7, 2])
        pairs = [p for p in self.tables['pairs'] if p['candidate'] == 'Z' and not p['warmup']]
        self.assertEqual((len(pairs), sum(p['eligible'] for p in pairs)), (7, 3))
        self.assertFalse(any(p['eligible'] and p['context'] for p in pairs))
        change = next(s for s in self.staged['stage_change'] if s['candidate'] == 'Z')
        self.assertEqual((change['n'], change['identical_reply']), (3, 1))

    def test_reference_counts_and_technical_pass_with_tail_cuts(self):
        for label, expected in [('common', (25,24,24)), ('controls', (8,8,8)),
                                ('wire', (10,10,10)), ('recovery', (8,8,5))]:
            c = self.coverage[label]
            self.assertEqual((c['received'], c['valid'], c['passed']), expected)
        g = self.groups['common', 'all']
        self.assertEqual((g['received'], g['usable'], g['tail_cut'], g['stall_over300']), (25,24,3,8))
        common = [r for r in self.tables['rows'] if r['label'] == 'common']
        self.assertEqual({r['id'] for r in common if r['tail_cuts'] and not r['failed']},
                         {'w05_cpu_gpu', 'w06_long_input', 'p04_long_pause600'})
        self.assertTrue({'unexpected_barge', 'pre_end_buffer_limit'} <= set(row(common, 'w_30s')['failures']))
        self.assertEqual(self.coverage['recovery']['follow_ok'], 8)
        self.assertEqual(self.coverage['recovery']['failures']['false_cut'], 3)

    def test_different_setup_reply_blocks_all_followups(self):
        records = load(DEV)
        change_reply(row(records, 's1_t02'), '开发副本对照')
        pairs, _ = self.followups(records)
        self.assertTrue(all(not p['eligible'] and 'history_mismatch' in p['excluded'] for p in pairs))

    def test_invalid_setup_blocks_all_followups(self):
        records = load(DEV)
        row(records, 's1_t02')['events'].insert(0, [-150, {'type': 'state', 'state': 'thinking', 'trigger': 'edge_max_buffer'}])
        pairs, changed = self.followups(records)
        self.assertTrue(all(not p['eligible'] and 'unverified_history' in row(changed, p['id'])['failures'] for p in pairs))

    def test_divergent_commit_state_blocks_all_four_followups(self):
        for status in ({'history_uncommitted': True}, {'history_status': 'user_with_audio_notice'}):
            with self.subTest(status=status):
                records = load(DEV)
                setup = row(records, 's1_t02')
                metrics = dict(status, tts_tail_cuts_clauses=1)
                setup['metrics'].update(metrics)
                for _, e in setup['events']:
                    if e['type'] == 'llm_final':
                        e['metrics'].update(metrics)
                    if e['type'] == 'tts_clause' and e['clause_idx'] == 2:
                        e['tail_cut'] = True
                pairs, changed = self.followups(records)
                self.assertEqual(row(changed, 's1_t02')['tail_cuts'], [2])
                self.assertTrue(all(not p['eligible'] and 'history_mismatch' in p['excluded'] for p in pairs))

    def test_missing_duration_preserves_onset_and_aligns_stall_denominators(self):
        records = load(DEV)
        del records[0]['audio_ms']
        result = self.copy_and_score(DEV, records)
        trial = row([r for r in result['rows'] if r['label'] == 'changed'], records[0]['id'])
        self.assertTrue(trial['performance'])
        self.assertIsNone(trial['audio_ms'])
        output = stages.build(result)
        group = next(g for g in output['stage_groups'] if g['label']=='changed' and g['scope']=='all')
        self.assertEqual((group['usable'], group['web_sustained_ms_n'], group['audio_ms_n'], group['stall_rate_n']),
                         (7,7,6,6))
        known = [r for r in result['rows'] if r['label']=='changed' and not r['warmup'] and r['audio_ms']]
        self.assertEqual(group['stall_rate_pcm_ms'], sum(r['audio_ms'] for r in known))
        self.assertEqual(group['stall_rate_underrun_ms'], sum(r['web_underrun_ms'] for r in known))
        change = output['stage_change'][0]
        self.assertEqual((change['strict_n'],change['strict_web_sustained_ms']['n'],change['strict_audio_ms']['n']), (7,7,6))

    def test_risk_semantic_failure_can_still_be_measured(self):
        self.assertTrue(report.score.context_score(CASES['s1_t03'], '我的名字不是小明。')['alias_pass'])
        records = load(DEV)
        change_reply(row(records, 's1_t03'), '我叫小张。')
        result = self.copy_and_score(DEV, records)
        trial = row([r for r in result['rows'] if r['label'] == 'changed'], 's1_t03')
        self.assertTrue(trial['failed'] and trial['performance'] and not trial['context_pass'])
        self.assertIn('s1_t03', {p['id'] for p in stages.build(result)['stage_pairs']})

    def test_rejected_explicit_eos_kept_in_intent_but_excluded_from_pairs(self):
        records = load(CONTROLS)
        self.assertTrue(all(r['eos_accepted'] for r in records))
        first = records[0]
        first['eos_accepted'] = False
        for _, event in first['events']:
            if event['type'] == 'asr_final':
                event['trigger'] = 'text_request'
        result = self.copy_and_score(CONTROLS, records)
        batch = result['coverage'][1]
        ep = batch['endpoint']
        self.assertEqual((batch['received'], batch['valid'], batch['passed']), (8,7,7))
        self.assertEqual((ep['requested'],ep['accepted'],ep['intent_valid']), (8,7,8))
        self.assertEqual((ep['intent_web_sustained_ms']['n'],ep['accepted_web_sustained_ms']['n']), (8,7))
        self.assertEqual(ep['triggers']['text_request'], 1)
        self.assertIn('eos_not_accepted',row(result['pairs'], first['id'])['candidate_failures'])
        self.assertNotIn(first['id'], {p['id'] for p in stages.build(result)['stage_pairs']})

    def test_invalid_recovery_injection_counts_only_in_raw_followup(self):
        records = load(RUNS / 'refB-recovery', 'recovery')
        bad = next(r for r in records if r['id'] != 'echo')
        bad['input_hashes']['injection'] = '0' * 64
        summary, probes = report.probes('recovery', records, CASES)
        self.assertFalse(row(probes, bad['id'])['evaluable'])
        self.assertEqual((summary['valid'], summary['response_ok'], summary['follow_ok'], summary['follow_onset_ms']['n']),
                         (7,7,7,7))
        self.assertEqual((summary['follow_attempted_all'], summary['follow_ok_all']), (8,8))
