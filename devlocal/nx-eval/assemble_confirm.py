"""Require 20ms activity in a 50ms span before exposing original packets."""
from assemble_onset import assemble,write,Path,unified_diff
f='gateway/session_orchestrator.py'
src=(Path('apps/Y')/f).read_text()
s=src.replace('pending_onset = bytearray()','pending_onset = []').replace('onset_windows = 0','onset_windows = []\n                checked_windows = 0\n                confirmed = False')
s=s.replace('if confirm_onset and not emitted and act:\n                                onset_windows += 1','''if confirm_onset and not confirmed:
                                checked_windows += 1
                                onset_windows.append(act)
                                if len(onset_windows) > 10:
                                    onset_windows.pop(0)
                                confirmed = sum(onset_windows) >= 4''')
a=s.index('                            pending_onset.extend(out)'); b=s.index('                        if tail_aborted:',a)
s=s[:a]+'''                            if out:
                                pending_onset.append(bytes(out))
                            if not confirmed:
                                if tail_aborted or checked_windows * win_ms >= abort_ms:
                                    break
                                continue
                            emitted = True
                            for packet in pending_onset:
                                yield packet
                            pending_onset.clear()
                        elif out:
                            emitted = True
                            yield bytes(out)
'''+s[b:]
p=Path('tts/extra/confirmed_packets.patch');delta=''.join(unified_diff(src.splitlines(True),s.splitlines(True),'a/'+f,'b/'+f))
if p.exists():assert p.read_text()==delta
else:p.write_text(delta)
assemble('Z','Y',[str(p)]);write('Z23','Y23',APP_VARIANT='Z');write('Zoff','Z23',TTS_CONFIRM_ONSET=0)
