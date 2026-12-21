"""Reject narrowband beeps even if their fundamental sweeps."""
from assemble_noise22 import METHOD,assemble,write,Path,unified_diff

def build():
    path='gateway/session_orchestrator.py'
    old=(Path('apps/Interrupt')/path).read_text()
    initial=(Path('apps/Noise22')/path).read_text()
    assert initial.count(METHOD)==1
    before='        pitch = lags[good].argmax(axis=1)'
    after='''        # A phone alert can have a varying fundamental. Require energy at
        # several distinct frequencies at once, on more than an isolated frame.
        bins = spec[good]
        peaks = (bins[:, 1:-1] > bins[:, :-2]) & (bins[:, 1:-1] > bins[:, 2:])
        peaks &= bins[:, 1:-1] > (np.median(bins, axis=1, keepdims=True) * 24.0)
        rich = np.count_nonzero(peaks, axis=1) >= 3
        if np.count_nonzero(rich) < max(4, len(bins) // 5):
            return False
        # A stationary chime can have three strong harmonics. If the same
        # frequency band dominates almost all frames, preserve the noise veto.
        dominant = bins.argmax(axis=1)
        if np.mean(np.abs(dominant - np.median(dominant)) <= 1) >= 0.97:
            return False
        pitch = lags[good].argmax(axis=1)''' 
    assert initial.count(before)==1
    new=initial.replace(before,after)
    delta=''.join(unified_diff(old.splitlines(True),new.splitlines(True),'a/'+path,'b/'+path))
    patch=Path('asr/noise22/varied.patch')
    if not patch.exists():patch.write_text(delta)
    assert patch.read_text()==delta
    assemble('Noise26','Interrupt',[patch]);write('N26v','C11',APP_VARIANT='Noise26',EDGE_MODULATED_VOICE=1)
if __name__=='__main__':build()
