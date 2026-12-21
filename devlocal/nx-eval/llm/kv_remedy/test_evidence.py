#!/usr/bin/env python3
"""Local-only evidence tests, including a CPU test of the patch's Rust code."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from evidence import HERE, ROOT, arithmetic, bf16, config, report, verify_mask


class Tests(unittest.TestCase):
    def test_ties_even(self):
        self.assertEqual(bf16(1 + 1/256), 1)
        self.assertEqual(bf16(1 + 3/256), 1 + 4/256)
        self.assertEqual(bf16(-1 - 1/256), -1)

    def test_arithmetic(self):
        a = arithmetic()
        self.assertEqual([a['attention'][k] for k in ('prefill','decode')], [0.4765625, 0.478515625])
        self.assertEqual(a['residual_rms']['prefill'], [1.265625, 0.6328125])
        self.assertEqual(a['residual_rms']['decode'], [1.265625, 0.62890625])

    def test_mask(self):
        for keep in [0, 1, 43, 63, 64, 65, 127, 128, 129, 199, 255, 256, 511]:
            for rows in [64, 128, 192, 256, 512]:
                verify_mask(keep, rows, rows, keep + rows)
        for keys in [64, 43+19, 43+63, 43+65]:
            with self.assertRaises(ValueError):
                verify_mask(43, 19, 64, keys)

    def test_real_runs(self):
        data = report(ROOT / 'runs')
        self.assertEqual([data[k] for k in ('Ubase_U0_fixed','K_KU_fixed','K_KU_differential_arms')], [24,24,50])
        self.assertFalse(data['KU']['pass_exact'])
        self.assertEqual(data['synthetic_mask_cases'], 62)
        for suite, exact, cached, sources, first in [('fixed',17,4332,5,1),('differential',20,1347,4,3)]:
            metrics = data['KU'][suite]
            self.assertEqual((metrics['exact'],metrics['reused']), (exact,cached))
            different = metrics['different']
            self.assertTrue(all(row['source'] in ('direct','inherited') for row in different))
            self.assertEqual(sum(row['source']=='direct' for row in different),sources)
            self.assertEqual(sum(row['first_id_1based']==1 for row in different),first)

    def test_reject_mixed_evidence(self):
        with self.assertRaisesRegex(ValueError,'PROMPT_ONLY'):
            config(ROOT/'runs/llmKU', 1, 1, True)

    def test_patch(self):
        original = (HERE.parent/'kv.patch').read_text()
        planner = original.split('@@ -0,0 +1,173 @@\n')[1].split('diff -ruN ')[0]
        publish = original.split('@@ -634,8 +708,23 @@\n')[1].split('@@ ')[0]
        def postimage(hunk):
            return ''.join(line[1:] for line in hunk.splitlines(keepends=True) if line.startswith(('+',' ')))
        with TemporaryDirectory(dir=HERE) as tmp:
            src = Path(tmp)/'llm-server/src'
            src.mkdir(parents=True)
            (src/'kv_reuse.rs').write_text(postimage(planner))
            main = src/'main.rs'
            main.write_text('\n'*707 + postimage(publish))
            subprocess.run(['patch','-p1','-F','0','-f','-i',str(HERE/'prompt_boundary.patch')],cwd=tmp,check=True)
            block = main.read_text().split('    if plan.save {',1)[1].split('    if profile {',1)[0]
            harness = '''
mod kv_reuse;
use std::cell::RefCell;
struct State { kv_entry: RefCell<Option<kv_reuse::Entry<u32>>> }
struct Input { kv_session_id: Option<String>, kv_turn: Option<u64>, messages: Vec<u32> }
fn publish(state: &State, prompt_tokens: Vec<u32>, forwarded: usize) {
    let plan = kv_reuse::Plan::miss("reset",true);
    let req = Input { kv_session_id: Some("s".into()), kv_turn: Some(1), messages: vec![10, 20] };
    let enable_thinking = false;
    if plan.save {''' + block + '''
}
#[test]
fn published_rows() {
    let state = State { kv_entry: RefCell::new(None) };
    for (prev, generated, n) in [(43,0,62), (62,12,92), (99,23,141), (176,23,218),
                                  (63,2,66), (64,20,110), (127,13,150), (128,1,162)] {
        let ids = (0..n as u32).collect::<Vec<_>>();
        publish(&state,ids[..prev].to_vec(),generated);
        let old = state.kv_entry.take().unwrap();
        assert_eq!(old.prompt,&ids[..prev]);
        let p = kv_reuse::Request {session: Some("s"),turn: Some(2),messages: &[10,20,30,40],
                reset: false, thinking: false, prompt: &ids}.plan(Some(old),true,true);
        assert_eq!((p.cached,p.live,p.reason),(prev,prev+generated,"hit"));
        assert_eq!(ids[p.cached..].first().copied(),Some(prev as u32));
    }
    publish(&state,vec![1],usize::MAX);
    assert!(state.kv_entry.take().is_none());
}
'''
            main.write_text(harness)
            subprocess.run(['rustc','--edition=2021','--test',str(main),'-o','test'],cwd=tmp,
                           env=dict(os.environ,TMPDIR=tmp),check=True)
            subprocess.run([str(Path(tmp)/'test')],cwd=tmp,check=True)


if __name__ == '__main__':
    unittest.main()
