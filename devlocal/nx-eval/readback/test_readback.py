"""Offline checks. No worker or board needed."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave

import numpy as np
import readback as rb


class ReadbackTest(unittest.TestCase):
    def test_scores(self):
        self.assertEqual(rb.score('你好！Ａ 9', '你好a９')['cer'], 0)
        self.assertIsNone(rb.score('！？', '好'))
        ref = '今天晴天。我们出去玩。记得带伞！'
        lost = rb.score(ref, '今天晴天。记得带伞。')
        self.assertEqual(lost['deletions'], 5)
        self.assertEqual(lost['missing_sentences'][0]['sentence'], '我们出去玩')
        self.assertEqual(lost['dropped_spans'][0]['text'], '我们出去玩')
        extra = rb.score(ref, ref+'记得带伞。')
        self.assertEqual(extra['insertions'], 4)
        self.assertEqual(extra['repeated_sentences'], ['记得带伞'])
        self.assertEqual(extra['repeated_phrases'], ['记得带伞'])
        self.assertEqual(rb.score('重复。重复！', '重复重复')['repeated_sentences'], [])
        self.assertEqual(rb.score('好啊', '')['cer'], 1)
        self.assertEqual(rb.score('天气', '天气很好啊')['cer'], 1.5)

    def test_coverage(self):
        for n in (1,2,3,4,26*rb.SR-2,26*rb.SR-1,26*rb.SR,66*rb.SR+7):
            x = np.full(n, 1500, dtype='<i2')
            cursor = 0
            for a, b, reason in rb.spans(x):
                self.assertEqual(cursor, a)
                self.assertIn(reason, ('low_energy_fallback','end'))
                pcm = rb.resample(x[a:b])
                self.assertLess(len(pcm), 26*32000)
                self.assertEqual(len(pcm)//2, ((b-a)*2+2)//3)
                cursor = b
            self.assertEqual(cursor, len(x))

    def test_lowpass(self):
        t = np.arange(rb.SR)/rb.SR
        for f, expected in [(1000, 10000), (10000, 0)]:
            x = (np.sin(t*2*np.pi*f)*10000).astype('<i2')
            y = np.frombuffer(rb.resample(x), '<i2')
            self.assertAlmostEqual(np.max(np.abs(y[80:-80])), expected, delta=10)

    def test_voice(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            folder = Path(tmp)
            x = np.full(30*rb.SR, 1500, dtype='<i2')
            x[20*rb.SR:21*rb.SR] = 0
            with wave.open(str(folder/'a.wav'), 'wb') as f:
                f.setparams((1, 2, rb.SR, 0, 'NONE',''))
                f.writeframes(x.tobytes())
            row = dict(group='base', tag='a', reply='你好世界。', ref='不同的用户输入',
                       timeline=[[100,1,x.nbytes]], events=[[200,dict(type='tts_clause',text='你好世界')]])
            rows = [row, dict(row,group='interrupt',tag='interrupt_a'), dict(row,tag='missing'),
                    dict(row,tag='silent',timeline=[],reply='',replies=0)]
            (folder/'voice.jsonl').write_text('\n'.join(map(json.dumps,rows)))
            items = list(rb.voice_items(folder))
            self.assertEqual(len(items), 3)
            replies = [dict(text=t,stopped_reason='eos') for t in ('你好','世界')]
            with patch.object(rb, 'transcribe', side_effect=replies):
                for item in items:
                    rb.process(item)
            self.assertEqual(items[0]['chunks'][0]['end_sample'], int(20.5*rb.SR))
            self.assertEqual(items[0]['clause_vs_reply']['cer'], 0)
            stats = rb.summary(items)
            self.assertEqual(stats['statuses'], dict(ok=1,error=1,no_output=1))
            self.assertEqual(stats['cer'], 0)
            self.assertEqual(stats['scored'], 1)

    def test_tts_integrity(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            folder = Path(tmp)
            report = dict(rounds=1, texts=dict(short='你好'), rows=[dict(key='short', round=0, sha256='invalid')])
            (folder/'results.json').write_text(json.dumps(report))
            (folder/'pcm').mkdir()
            (folder/'pcm/short_0.pcm').write_bytes(bytes(42))
            item, = rb.tts_items(folder)
            rb.process(item, dry_run=True)
            self.assertIn('SHA256 mismatch', item['error'])


if __name__ == '__main__':
    unittest.main()
