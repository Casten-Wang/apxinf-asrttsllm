"""Add a spectral concentration veto for tonal noise. Preserve the failed trial."""
from assemble_noise22 import METHOD,assemble,write,Path,unified_diff

def build():
    path='gateway/session_orchestrator.py'
    old=(Path('apps/Interrupt')/path).read_text()
    initial=(Path('apps/Noise22')/path).read_text()
    assert initial.count(METHOD)==1
    before='        good = (flat < 0.24) & (lags.max(axis=1) > 0.30)'
    after='''        # A modulated alert tone may have a changing peak lag under noise.
        # Exclude frames dominated by a single frequency plus adjacent bins.
        band = spec[:, :-2] + spec[:, 1:-1] + spec[:, 2:]
        tonal = band.max(axis=1) / spec.sum(axis=1)
        good = (flat < 0.24) & (lags.max(axis=1) > 0.30) & (tonal < 0.50)'''
    assert initial.count(before)==1
    new=initial.replace(before,after)
    delta=''.join(unified_diff(old.splitlines(True),new.splitlines(True),'a/'+path,'b/'+path))
    patch=Path('asr/noise22/tonal.patch')
    if not patch.exists():patch.write_text(delta)
    assert patch.read_text()==delta
    assemble('Noise23','Interrupt',[patch]);write('N23v','C11',APP_VARIANT='Noise23',EDGE_MODULATED_VOICE=1)
if __name__=='__main__':build()
