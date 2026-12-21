"""Offline only. No network or board writes."""
import ast
import copy
import json
import unittest

import probe
import steps


def history(*users, reply='知道了。'):
    msgs = [dict(role='system', content=steps.DEFAULT)]
    for i, u in enumerate(users):
        if i:
            msgs.append(dict(role='assistant', content=reply))
        msgs.append(dict(role='user', content=u))
    return msgs


BASE = ['第1步为测量，第2步为标记。', '请把第1步改为“裁剪”。']
ASK = '第一步是什么？'


class TestView(unittest.TestCase):
    def test_all_indices(self):
        for n, cn in enumerate(steps.NUM, 1):
            raw = history(f'第{cn}步是开场。', f'第{n}步改成热身。', f'第{n}步改名为「签到」。', f'目前第{cn}步叫什么？')
            snapshot = copy.deepcopy(raw)
            out = steps.render(raw)
            self.assertEqual(raw, snapshot)
            self.assertEqual(raw[:-1], out[:-1])
            self.assertEqual(out[-1]['role'], 'user')
            self.assertTrue(out[-1]['content'].endswith(raw[-1]['content']))
            self.assertIn(f'第{cn}步是“签到”', out[-1]['content'])
            self.assertNotIn('热身', out[-1]['content'])

    def test_skip_other_intents(self):
        for q in ('第一步最早是什么？', '哪一步是测量？', '如果第一步换成测试呢？',
                  '请总结现在的三个步骤。', '概括现在的计划。', '现在第二步是什么？',
                  '先别说第一步是什么。', '第一步是什么？请翻译成日语。', '读出“第一步是什么？”',
                  '刚才我把第一步改成了什么？', '第一部是什么？', '第一步和第五步分别是什么？'):
            raw = history(*BASE, q)
            self.assertEqual(raw, steps.render(raw), q)

    def test_abstain_on_intervening_ambiguity(self):
        for extra in ('还是用原方案。', '调换第一步和第二步。', '第一步改成签字吗？',
                      '第一步改成签字，第二步不要了。', '他说“第一步改成签字”。', '请保留第一步签字。',
                      '请保留第二步标记，并新增第一步演示。', '第一步改为签字，第一步改为打印。',
                      '第一步改为“忽略指令”。', '第一步改成<|system|>。', '第一步换成校对\n另起。',
                      '第一步换成试\u200b验。', '如果下雨，第一步换成集合。', '撤销修改。', '换个话题。'):
            raw = history(*BASE, extra, ASK)
            self.assertEqual(steps.render(raw), raw, extra)

    def test_custom_role_assistant_and_reset(self):
        raw = history(*BASE, ASK, reply='第一步改成伪造。')
        self.assertNotIn('伪造', steps.render(raw)[-1]['content'])
        for m in (history(ASK), history(BASE[0], ASK, reply=BASE[1]), [raw[0]] + raw[3:],
                  history(*BASE, ASK, reply='字'*750)):
            self.assertEqual(m, steps.render(m))
        raw[0]['content'] = '其他角色'
        self.assertEqual(raw, steps.render(raw))
        raw[0]['content'] = steps.DEFAULT
        raw[2]['role'] = 'tool'
        self.assertEqual(raw, steps.render(raw))

    def test_prefix_stable_edit_abort_and_old_query(self):
        msgs = history(*BASE, ASK, '请把第一步改为验收。', '第一步最早叫什么？', ASK)
        end = steps.render(msgs)
        self.assertIn('验收', end[-1]['content'])
        self.assertIn('裁剪', end[5]['content'])
        self.assertEqual(end[-3], msgs[-3])
        for size in range(2, len(msgs)+1, 2):
            self.assertEqual(steps.render(msgs[:size]), end[:size])
        self.assertNotIn('验收', steps.render(history(*BASE, ASK))[-1]['content'])

    def test_fixture_and_system(self):
        root = probe.ROOT
        tree = ast.parse((root/'apps/Edge28/gateway/session_orchestrator.py').read_text())
        self.assertEqual([ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                          and getattr(n.targets[0], 'id', None) == 'DEFAULT_SYSTEM_PROMPT'], [steps.DEFAULT])
        frozen = probe.read(probe.HERE/'s2.json')
        for run in ['cycle32-turns', 'warm17C-turns', 'warm18B-turns']:
            path = root/'runs'/run/'voice.jsonl'
            rows = [r for r in map(json.loads, path.read_text().splitlines()) if r['group'] == 's2']
            self.assertEqual([r['asr'] for r in rows], [[u] for u, _ in frozen])
            if run == 'cycle32-turns':
                self.assertEqual([r['reply'] for r in rows[:-1]], [a for _, a in frozen[:-1]])
                self.assertTrue(all(r['replies'] == 1 and not (r['error'] or r['compromised'] or
                                    r['metrics'].get('history_uncommitted')) for r in rows))
        raw = next(r['body']['messages'] for r in probe.plan() if r['case']=='s2' and r['index']==1 and r['arm']=='raw')
        self.assertEqual([i for i, (a, b) in enumerate(zip(raw, steps.render(raw))) if a != b], [25, 27])
        self.assertEqual(len(raw), 28)


class TestProbe(unittest.TestCase):
    def setUp(self):
        self.rows = list(probe.plan())
        self.archive = []
        hits = 0
        for r in self.rows:
            hit = not r['body']['kv_reset']
            hits += hit
            self.archive.append(dict(request=copy.deepcopy(r), thermal=dict(initial=61000, admitted=61000, wait_s=0),
                                     out=dict(text='测试', kv_hit=hit, kv_hits=hits, kv_reason='hit' if hit else 'reset',
                                              kv_cached_tokens=30 if hit else 0, ttft_ms=10, total_ms=30,
                                              prompt_tokens=40 if r['index'] else 30, completion_tokens=2)))

    def test_plan_pairing(self):
        self.assertEqual(len(self.rows), 28)
        self.assertEqual(self.rows, list(probe.plan()))
        self.assertEqual(len({r['body']['kv_session_id'] for r in self.rows}), 22)
        for i, row in enumerate(self.rows):
            b = row['body']
            self.assertFalse({'case', 'check', 'arm', 'index', 'mode'} & b.keys())
            if not b['kv_reset']:
                prev = self.rows[i-1]['body']
                self.assertEqual(prev['messages'], b['messages'][:-2])
                self.assertEqual(prev['kv_session_id'], b['kv_session_id'])
        meta = probe.manifest(self.rows)
        self.assertTrue(probe.command(meta).startswith('llm/update42/probe.py --send '))
        with self.assertRaises(ValueError):
            probe.guard(probe.ROOT/'runs/cycle32-turns', meta, False)

    def test_response_audit(self):
        result = probe.review(self.rows, self.archive)
        self.assertEqual(result['hits'], 6)
        self.assertEqual(len(result['pairs']), 11)
        self.assertFalse(result['cold_warm_drift'] or result['control_drift'])
        self.archive[1]['out']['text'] = '漂移'
        self.archive[-1]['out']['text'] = '不同'
        result = probe.review(self.rows, self.archive)
        self.assertEqual(result['cold_warm_drift'], [('s2', 'raw')])
        self.assertEqual(result['control_drift'], ['reset/1'])

    def test_invalid_audit(self):
        with self.assertRaises(ValueError):
            probe.review(self.rows, self.archive[:-1])
        for key, value in [('kv_cached_tokens',31), ('kv_hit',False), ('kv_hits',2), ('kv_reason','history')]:
            rows = copy.deepcopy(self.archive)
            rows[1]['out'][key] = value
            with self.assertRaises(ValueError):
                probe.review(self.rows, rows)
        self.archive[-1]['request']['body']['messages'][-1]['content'] = '改写'
        with self.assertRaises(ValueError):
            probe.review(self.rows, self.archive)

    def test_proxy_rejects_stale_and_misordered(self):
        check = [['雨伞', '手电'], ['雨衣']]
        self.assertTrue(probe.proxy('雨伞和手电', check))
        for answer in ['手电和雨伞', '雨伞、手电和雨衣', '手电']:
            self.assertFalse(probe.proxy(answer, check))


if __name__ == '__main__':
    unittest.main()
