"""Add a spectral concentration veto for tonal noise. Preserve the failed trial."""
from assemble_noise22 import METHOD,assemble,write,Path,unified_diff

def build():
    path='gateway/session_orchestrator.py'
    old=(Path('apps/Interrupt')/path).read_text()
    initial=(Path('apps/Noise22')/path).read_text()
    assert initial.count(METHOD)==1
    before='        good = (flat < 0.24) & (lags.max(axis=1) > 0.30)'
    after='''        good = (flat < 0.24) & (lags.max(axis=1) > 0.30)
        # Check persistence across frames. A voiced vowel can be narrowband
        # for several frames, but steady hum and pulsed beeps retain one peak.
        bins = spec[good, 1:].argmax(axis=1)
        if bins.size and np.mean(np.abs(bins - np.median(bins)) <= 1) >= 0.85:
            return False'''
    assert initial.count(before)==1
    new=initial.replace(before,after)
    delta=''.join(unified_diff(old.splitlines(True),new.splitlines(True),'a/'+path,'b/'+path))
    patch=Path('asr/noise22/steady.patch')
    if not patch.exists():patch.write_text(delta)
    assert patch.read_text()==delta
    assemble('Noise24','Interrupt',[patch]);write('N24v','C11',APP_VARIANT='Noise24',EDGE_MODULATED_VOICE=1)
if __name__=='__main__':build()
