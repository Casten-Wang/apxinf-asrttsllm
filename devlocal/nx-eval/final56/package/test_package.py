"""Offline regression. Only writes to a private temporary tree inside reports/package56."""
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest

import assemble


class TestDelivery(unittest.TestCase):
    def test_archive(self):
        source = assemble.OUT / (assemble.NAME + '.tar.gz')
        checksum = source.with_suffix('.gz.sha256').read_text()
        self.assertEqual(checksum, f'{assemble.sha(source.read_bytes())}  {source.name}\n')
        files = assemble.payload()
        self.assertEqual(assemble.archive(files), source.read_bytes())
        self.assertFalse(any(p.endswith(('.wav','.jsonl','.log','.onnx','.bf16','.safetensors','.pyc')) for p in files))
        self.assertEqual(len(files), 80)
        with tempfile.TemporaryDirectory(dir=assemble.OUT) as work:
            with tarfile.open(source) as tar:
                self.assertEqual(tar.getnames(), [assemble.NAME+'/'+p for p in sorted(files)])
                for m in tar:
                    self.assertTrue(m.isfile() and '..' not in Path(m.name).parts and not Path(m.name).is_absolute())
                    self.assertEqual((m.mtime, m.uid, m.gid), (0,0,0))
            subprocess.run(['tar','-xzf',str(source),'-C',work],check=True)
            root = Path(work)/assemble.NAME

            def check(failure=None):
                result = subprocess.run([sys.executable,'-B','verify.py'], cwd=root, capture_output=True, text=True)
                if failure is None:
                    self.assertEqual(result.returncode, 0, result.stderr)
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(failure, result.stderr)

            check()
            cfg = root/'F32.json'
            cfg.write_bytes(cfg.read_bytes() + b' ')
            check('unexpected or changed')
            cfg.unlink()
            check('missing:')
            cfg.write_bytes(files['F32.json'])
            binary = root/'native/llm/apxinf-llm-server'
            binary.chmod(0o644)
            check('mode:')
            binary.chmod(0o755)
            extra = root/'unexpected.txt'
            extra.write_text('offline test')
            check('unexpected or changed')
            extra.unlink()
            extra.symlink_to(cfg)
            check('unexpected.txt')
            extra.unlink()
            check()
            for name in ('fitF32','cycle32-common','cycle32-turns'):
                command, = json.loads((root/'evidence'/f'{name}.invocation.json').read_bytes())['commands']
                subprocess.run([sys.executable,'-B',str(root/'eval/admission.py'),'F32',name,*command.split()[1:]],
                               cwd=assemble.ROOT,check=True)


if __name__ == '__main__':
    unittest.main()
