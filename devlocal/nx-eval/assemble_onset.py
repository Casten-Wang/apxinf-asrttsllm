"""Do not make a clause irrevocable on an isolated transient."""
from assemble_safe import assemble,write,Path
from difflib import unified_diff

def change(src):
    a=src.index('    async def _tts_stream_clause_robust(');b=src.index('    async def _tts_stream_clause(',a);s=src[a:b]
    def sub(old,new):
        nonlocal s
        assert s.count(old)==1,old
        s=s.replace(old,new)
    sub('                emitted = False','''                emitted = False
                # Buffer until at least 20 ms of active windows have accumulated.
                # Preserve the original PCM, including weak initial consonants.
                pending_onset = bytearray()
                onset_windows = 0
                confirm_onset = os.getenv("TTS_CONFIRM_ONSET") == "1"''')
    sub('                            if trimming:\n','''                            if confirm_onset and not emitted and act:
                                onset_windows += 1
                            if trimming:
''')
    sub('                                    emitted = True','''                                    # Commit only when a packet leaves this generator.''')
    sub('                        if out:\n                            yield bytes(out)', '''                        if not emitted and confirm_onset:
                            pending_onset.extend(out)
                            if onset_windows >= 4:
                                out = pending_onset
                            elif tail_aborted or lead_ms >= abort_ms or (not trimming and tail_sil_ms >= abort_ms):
                                # No PCM escaped. A retry cannot duplicate the onset.
                                break
                            else:
                                continue
                        if out:
                            emitted = True
                            yield bytes(out)
                            pending_onset.clear()''')
    return src[:a]+s+src[b:]
if __name__=='__main__':
    f='gateway/session_orchestrator.py';src=(Path('apps/X')/f).read_text();dst=change(src)
    patch=Path('tts/extra/confirm_onset.patch');delta=''.join(unified_diff(src.splitlines(True),dst.splitlines(True),'a/'+f,'b/'+f))
    if patch.exists():assert patch.read_text()==delta
    else:patch.write_text(delta)
    assemble('Y','X',[str(patch)]);write('Y23','X23',APP_VARIANT='Y',TTS_CONFIRM_ONSET=1)
