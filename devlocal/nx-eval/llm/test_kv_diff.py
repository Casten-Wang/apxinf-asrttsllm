import contextlib
import io
import json
import types
import unittest
from unittest.mock import patch
import kv_diff as k
args = types.SimpleNamespace(tokens=8, repeats=3, skip_cancel=False, require_ids=True, host='localhost', port=18402, timeout=1)

class Dummy:
    """Deterministic protocol peer. No model, HTTP connection or GPU required."""
    old = None
    hits = 0

    def __call__(self, args, b, cancel=False):
        c = self.old
        self.old = b
        if cancel:
            self.old = None
            return
        if 'kv_turn' not in b:
            reason = 'unkeyed'
            self.old = None
        elif b['kv_reset']:
            reason = 'reset'
        elif c is None:
            reason = 'cold'
        elif b['kv_session_id'] != c['kv_session_id']:
            reason = 'session'
        elif b['kv_turn'] != c['kv_turn'] + 1:
            reason = 'sequence'
            self.old = None
        elif b['messages'][:-2] != c['messages']:
            reason = 'history'
        else:
            reason = 'hit'
            self.hits += 1
        u = dict(kv_hit=reason == 'hit', kv_hits=self.hits, kv_reason=reason, kv_cached_tokens=9 if reason == 'hit' else 0, prompt_tokens=10, completion_tokens=1, kv_token_ids=[2], kv_last_sample=3, ttft_ms=17, tok_per_s=12)
        return dict(usage=u, text='A', wall_ms=25, client_ttft_ms=18)

class Test(unittest.TestCase):

    def test_replay(self):
        rows = json.loads(json.dumps(k.collect(args, Dummy())))
        with contextlib.redirect_stdout(io.StringIO()):
            report = k.compare(args, rows, Dummy())
            self.assertEqual(report['failures'], [])
            self.assertEqual(report['hits'], 9)
            rows[1]['a']['usage']['kv_token_ids'] = [3]
            rows[2]['expected'] = 'sequence'
            report = k.compare(args, rows, Dummy())
            self.assertEqual(len(report['failures']), 2)
            self.assertIn('kv_token_ids', report['failures'][0][1])

    def test_sse(self):
        with patch.object(k.http.client, 'HTTPConnection') as cls:
            resp = cls.return_value.getresponse.return_value.__enter__.return_value
            resp.status = 200
            a = b'data: {"choices":[{"delta":{"content":"X"}}]}\n\n'
            b = b'data: {"choices":[{"delta":{}}],"usage":{"kv_hits":2}}\n\n'
            resp.__iter__.return_value = [a, b, b'data: [DONE]\n\n']
            self.assertEqual(k.send(args, {'stream': True})['usage']['kv_hits'], 2)
            self.assertIsNone(k.send(args, {'stream': True}, True))
            cls.return_value.sock.setsockopt.assert_called_once()
            resp.__iter__.return_value = [a, b]
            with self.assertRaises(RuntimeError):
                k.send(args, {'stream': True})
            resp.read.return_value = b'{"choices":[{"message":{"content":"x"}}],"usage":{"kv_hits":3}}'
            self.assertEqual(k.send(args, {'stream': False})['usage']['kv_hits'], 3)
if __name__ == '__main__':
    unittest.main()
