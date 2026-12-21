"""Boundary and export checks for voice_report. No gateway, board or network."""
import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
import voice_report as report

CATALOG = ROOT / 'catalog.json'
CASES = {c['id']: c for c in json.loads(CATALOG.read_text())}
CONTROLS = ROOT / 'runs/refB-controls'
RECOVERY = ROOT / 'runs/refB-recovery'


def probes():
    return [json.loads(line) for line in (RECOVERY / 'recovery.jsonl').read_text().splitlines()]


class Endpoint(unittest.TestCase):
    def check(self, raw, triggers, expected, requested=True):
        r = dict(eos=requested, triggers=triggers, failures=[], performance=True)
        report.endpoint(raw, r)
        if requested:
            self.assertEqual(r['eos_status'], expected)
            self.assertTrue(r['eos_intent_performance'])
            self.assertEqual(r['eos_accepted'], expected=='accepted')
        self.assertEqual(bool(r['failures']), expected!='accepted')

    def test_legacy_event_and_missing_trigger(self):
        self.check({}, ['explicit_eos'], 'accepted')
        self.check({}, ['vad_hangover'], 'not_accepted')
        for triggers in ([], [None], [''], ['explicit_eos', 'explicit_eos']):
            self.check({'eos_accepted': True}, triggers, 'unverified')

    def test_conflicts_and_unexpected_explicit(self):
        for flag in (False, 1, 'true'):
            self.check({'eos_accepted': flag}, ['explicit_eos'], 'conflict')
        self.check({'eos_accepted': True}, ['vad_hangover'], 'conflict')
        self.check({'eos_sent_ms': None}, ['explicit_eos'], 'conflict')
        self.check({}, ['explicit_eos'], 'unexpected', requested=False)
        self.check({}, ['vad_hangover'], 'accepted', requested=False)

    def test_mixed_runs_expose_both_modes(self):
        rows = [dict(eos=mode, interrupt=False, warmup=False, group='base') for mode in (True,False)]
        groups = report.voice_groups(rows)
        self.assertEqual(groups['measured_auto'], [rows[1]])
        self.assertEqual(groups['measured_explicit_eos'], [rows[0]])


class Recovery(unittest.TestCase):
    def test_manifest_and_echo_verification(self):
        for rec in probes():
            for mode in ('missing','mismatch','invalid_digest'):
                with self.subTest(key=rec['id'], mode=mode):
                    name = 'recovery_' + rec['id'] + '_inject.wav'
                    modified = dict(rec, files={}, input_hashes=rec['input_hashes'].copy())
                    if mode=='mismatch':
                        modified['files'][name] = 'a'*64
                    elif mode=='invalid_digest':
                        modified['files'][name] = modified['input_hashes']['injection'] = 'bad'
                    summary, rows = report.probes('recovery', [modified], CASES)
                    self.assertFalse(rows[0]['evaluable'])
                    self.assertIn('input_hash_unverified', rows[0]['problems'])
                    self.assertEqual((summary['valid'],summary['follow_attempted'],summary['follow_onset_ms']['n']), (0,0,0))
                    self.assertIsNone(summary['follow_ok'])
                    self.assertEqual(summary['follow_attempted_all'], 1)

    def test_invalid_cut_inactive_duplicate_and_missing_onset(self):
        rows = probes()
        rows[0]['cut_ms'] = -1
        rows[1]['active_at_inject'] = False
        rows[2]['cut_ms'] = True
        del rows[3]['cut_ms']
        rows[4]['follow'].pop('onset_ms')
        rows.append(rows[5])
        summary, full = report.probes('recovery', rows, CASES)
        self.assertEqual(len(full), 9)
        self.assertEqual((summary['follow_attempted_all'],summary['valid'],summary['follow_ok']), (9,3,3))
        self.assertEqual(summary['follow_onset_ms']['n'], 2)
        self.assertEqual(summary['failures']['duplicate_case'], 2)
        self.assertEqual(summary['failures']['invalid_cut_observation'], 3)
        self.assertEqual(summary['failures']['inactive_injection'], 1)

    def test_offline_exports_retain_failed_probes(self):
        result, tables = report.collect([('C',CONTROLS),('R',RECOVERY)],CATALOG,None,0,0)
        with tempfile.TemporaryDirectory(dir=HERE) as tmp:
            out=Path(tmp)
            report.write(out,result,tables)
            with (out/'probes.csv').open(encoding='utf-8-sig') as f:
                records = list(csv.DictReader(f))
            self.assertEqual(len(records),8)
            self.assertEqual(sum('false_cut' in r['problems'] for r in records),3)
            summary = json.loads((out/'summary.json').read_text())
            self.assertEqual(summary['runs']['C']['single']['endpoint']['accepted'],8)
            self.assertEqual(summary['runs']['R']['recovery']['follow_ok'],8)
            text = next(out.glob('*.md')).read_text()
            self.assertIn('explicit_eos × 8', text)
            self.assertIn('有效追问成功/有效追问', text)
