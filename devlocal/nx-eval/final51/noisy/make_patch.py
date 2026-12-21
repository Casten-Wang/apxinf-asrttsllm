"""Produce one opt-in delta. Neither this file nor replay modifies Edge28."""
from pathlib import Path
from difflib import unified_diff
import hashlib

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
GATEWAY = Path('apps/Edge28/gateway/session_orchestrator.py')
FLAG = 'EDGE_NOISY_CONTINUATION'
BASE = (ROOT / GATEWAY).read_text()
assert hashlib.sha256(BASE.encode()).hexdigest() == '4c208f6f06677a22725aa469d8ad461b3050d34d3f3d070f6a6156b8003ce37f'


def candidate():
    code = BASE
    init = '        self._edge_noise_guard = os.environ.get("EDGE_NOISE_GUARD", "0") == "1"\n'
    reset = '        self._edge_noise_latched = False\n'
    frame = '        prob, is_speech = self.td.process_vad_frame(frame_s16)\n'
    assert code.count(init) == code.count(frame) == 1 and code.count(reset) == 2
    code = code.replace(init, init + f'        self._noisy_continuation = os.getenv("{FLAG}") == "1"\n')
    code = code.replace(reset, reset + '        self._last_weak = 0\n')
    insert = '                self._silence_frames += 1\n'
    assert code.count(insert)==1
    code = code.replace(insert,insert+'''                if self._noisy_continuation:
                    if self._silence_frames == 1:
                        self._last_weak = 0
                    if prob >= 0.30:
                        self._last_weak = self._silence_frames
''')
    method = '    async def _process_frame(self, frame_s16: np.ndarray) -> None:\n'
    assert code.count(method)==1
    code = code.replace(method,'''    def _defer_noisy_cut(self, threshold: int) -> bool:
        # A fixed budget per raw TEN gap, never renewed by weak evidence.
        n = self._silence_frames
        if (n >= threshold + 60 or not self._last_weak or n - self._last_weak >= 32
                or len(self._speech_buf) < 32):
            return False
        # Stable, nonzero broadband floor over the most recent 64 ms.
        x = np.asarray(self._speech_buf[-min(n, 32):], dtype=np.float32)
        d = x[:, 1:] - x[:, :-1]
        high = np.einsum("ij,ij->i", d, d)
        floor = float(high[-4:].min())
        if floor < d.shape[1] * (32768.0 ** 2) * 2e-4 or high[-4:].max() > 2 * floor:
            return False
        # Only a short grace without voiced energy. Beyond it require several
        # correlated frames in the raw VAD gap, not just a sustained noise bed.
        energy = np.einsum("ij,ij->i", x, x)
        return n < 24 or np.count_nonzero(high < 1.5 * energy) >= 3

''' + method)
    for name,threshold in [('text_{ep_cls}', 'ep_frames'),('text_no_asr','self.vad_hangover_frames')]:
        anchor = '                        await self._finalize_user_turn(\n                            trigger=f"'+name+'(sil={self._silence_frames})"'
        assert code.count(anchor)==1
        code=code.replace(anchor, '                        if self._noisy_continuation and self._defer_noisy_cut('+threshold+'):\n                            return\n'+anchor)
    compile(code, str(GATEWAY), 'exec')
    return code


def diff():
    return ''.join(unified_diff(BASE.splitlines(True), candidate().splitlines(True),
                                'a/' + str(GATEWAY), 'b/' + str(GATEWAY)))


if __name__ == '__main__':
    (HERE / 'continuation.patch').write_text(diff())
