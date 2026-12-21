"""Preserve speech islands in broadband noise on already VAD-triggered input."""
from assemble_safe import assemble,write,Path
from difflib import unified_diff

METHOD='''    @staticmethod
    def _edge_modulated_voice(audio_s16: np.ndarray) -> bool:
        # Only inspect audio already flagged by the original broadband guard.
        # A median over a whole phrase can hide vowels in long noisy pauses.
        if len(audio_s16) < 8000:
            return False
        x = audio_s16[-128000:].astype(np.float32) / 32768.0
        frames = np.lib.stride_tricks.sliding_window_view(x, 512)[::256]
        centered = frames - frames.mean(axis=1, keepdims=True)
        power = np.mean(centered * centered, axis=1)
        active = power[power >= 1e-5]
        if active.size < 24:
            return False
        floor = np.percentile(active, 15)
        # Compute features on energetic frames only. Keep original time indices.
        idx = np.flatnonzero(power > floor * 1.6)
        if idx.size < 8:
            return False
        v = centered[idx]
        spec = np.abs(np.fft.rfft(v * np.hanning(512), axis=1)) ** 2 + 1e-20
        flat = np.exp(np.mean(np.log(spec), axis=1)) / np.mean(spec, axis=1)
        ac = np.fft.irfft(np.abs(np.fft.rfft(v, n=1024, axis=1)) ** 2, axis=1)
        lags = ac[:, 40:215] / ac[:, :1]
        good = (flat < 0.24) & (lags.max(axis=1) > 0.30)
        if np.count_nonzero(good) < 8:
            return False
        # Require local persistence and distinguish a fixed tone from changing pitch.
        pitch = lags[good].argmax(axis=1)
        mask = np.zeros(len(frames), dtype=np.int32)
        mask[idx[good]] = 1
        return bool(np.ptp(pitch) >= 4 and np.max(np.convolve(mask, np.ones(12), 'valid')) >= 6)

    def _edge_input_noise(self, audio_s16: np.ndarray) -> Tuple[bool, float, float, int]:
        hit, flat, zcr, n = self._edge_is_noise_like(audio_s16)
        if hit and os.environ.get("EDGE_MODULATED_VOICE") == "1":
            if self._edge_modulated_voice(audio_s16):
                return False, flat, zcr, n
        return hit, flat, zcr, n

'''

def build():
    path='gateway/session_orchestrator.py'
    old=(Path('apps/Interrupt')/path).read_text()
    call='hit, flat, zcr, n = self._edge_is_noise_like(audio_s16)'
    assert old.count(call)==2
    new=old.replace(call,call.replace('_edge_is_noise_like','_edge_input_noise'))
    pos=new.index('    async def _edge_prebuffer_pcm(')
    new=new[:pos]+METHOD+new[pos:]
    delta=''.join(unified_diff(old.splitlines(True),new.splitlines(True),'a/'+path,'b/'+path))
    patch=Path('asr/noise22/voice.patch')
    if not patch.exists():patch.write_text(delta)
    assert patch.read_text()==delta
    assemble('Noise22','Interrupt',[patch]);write('N22','C11',APP_VARIANT='Noise22',EDGE_MODULATED_VOICE=1)
if __name__=='__main__':build()
