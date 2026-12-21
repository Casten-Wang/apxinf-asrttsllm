"""Opt-in weak-onset evidence for the Mandarin pack. Keep the original packets."""
from assemble_onset import assemble,write,Path,unified_diff
f='gateway/session_orchestrator.py'
src=(Path('apps/Z')/f).read_text()
s=src.replace('                checked_windows = 0','''                weak_windows = []
                weak_onset = os.getenv("TTS_CONFIRM_WEAK") == "1"
                checked_windows = 0''')
needle='                                confirmed = sum(onset_windows) >= 4'
assert s.count(needle)==1
s=s.replace(needle,needle+'''
                                if weak_onset and not confirmed:
                                    # Require a normal-level anchor in the same 50 ms.
                                    # A weak onset needs 30 ms, an ordinary one needs 20 ms.
                                    weak_windows.append(float(rms[wi]) > 0.5 * threshold)
                                    if len(weak_windows) > 10:
                                        weak_windows.pop(0)
                                    confirmed = any(onset_windows) and sum(weak_windows) >= 6''')
p=Path('tts/extra/soft_onset.patch');delta=''.join(unified_diff(src.splitlines(True),s.splitlines(True),'a/'+f,'b/'+f))
if p.exists():assert p.read_text()==delta
else:p.write_text(delta)
assemble('ZA','Z',[str(p)]);write('ZA23','Z23',APP_VARIANT='ZA',TTS_CONFIRM_WEAK=1)
