"""Create an isolated two-packet silence retry experiment. Do not change C11."""
from assemble_safe import assemble,write,Path
from difflib import unified_diff

PATCH=Path('tts/quiet17/quiet.patch')
WORKER='workers/qwen3_tts_server.py'
GW='gateway/session_orchestrator.py'

def build():
    def part(path,edits):
        before=after=(Path('apps/Interrupt')/path).read_text()
        for target,replacement in edits:
            assert after.count(target)==1,target
            after=after.replace(target,replacement)
        return ''.join(unified_diff(before.splitlines(True),after.splitlines(True),'a/'+path,'b/'+path))
    anchor='                        request["stop_silence_v1"] = [threshold, abort_ms, stall_ms]'
    gateway=part(GW,[(anchor,anchor+'''
                        if (attempt == 0 and len(candidates) > 1 and completion and confirm_onset
                                and os.environ.get("TTS_QUIET400") == "1"):
                            request["quiet_first_v1"] = True''')])
    anchor='def read_request(conn: socket.socket):'
    worker=part(WORKER,[(anchor,'''class QuietFirst(SilenceLimit):
    """Cancel an exceptionally quiet first attempt while a retry is available."""
    packets = 0
    prefix_quiet = True

    def observe(self, pcm):
        super().observe(pcm)
        if self.packets >= 2 or not self.prefix_quiet:
            return
        size = (3840, 5760)[self.packets]
        self.packets += 1
        self.prefix_quiet = (pcm.size == size and int(pcm.min()) >= -16
                             and int(pcm.max()) <= 16)
        if self.packets == 2 and self.prefix_quiet and not self.voiced:
            raise GatewayCut("quiet-first-400")


'''+anchor),('    return request["text"].strip(), limit, completion','''    if (completion and limit is not None and options == [0.01, 640, 1200]
            and request.get("quiet_first_v1") is True
            and os.environ.get("TTS_QUIET400") == "1"):
        limit = QuietFirst(*options)
    return request["text"].strip(), limit, completion''')])
    PATCH.parent.mkdir(exist_ok=True)
    if not PATCH.exists():PATCH.write_text(gateway+worker)
    assert PATCH.read_text()==gateway+worker
    assemble('Quiet17','Interrupt',[PATCH])
    write('Q17','C11',APP_VARIANT='Quiet17',TTS_QUIET400=1)
    write('Q17off','C11',APP_VARIANT='Quiet17',TTS_QUIET400=0)
if __name__=='__main__':build()
