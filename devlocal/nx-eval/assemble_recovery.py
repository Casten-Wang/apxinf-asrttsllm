"""Build a new snapshot without modifying Q. Acoustic diagnostics are opt-in."""
from assemble_safe import assemble, write
if __name__=='__main__':
    assemble('R','Q',['tts/extra/direct_cleanup.patch','asr/barge_probe.patch'])
    write('R23','Q23',APP_VARIANT='R')
    write('Rlog','R23',VAD_BARGE_ACOUSTIC_LOG=1)
