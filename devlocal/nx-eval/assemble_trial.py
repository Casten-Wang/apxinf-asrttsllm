from assemble_safe import assemble,write,Path
from difflib import unified_diff
if __name__=='__main__':
    file='gateway/session_orchestrator.py'
    orig=(Path('apps/S')/file).read_text()
    # On handoff, don't leave a pending prefix outside the final turn's task tree.
    s=orig.replace('''                # A speculative tail may be cancelled and relaunched on a pause.
                # Its cancellation must not cancel the shared immutable prefix.
                value, = await asyncio.gather(asyncio.shield(prefix), return_exceptions=True)''','''                # Propagate cancellation to pending work as well as the suffix.
                # A later speculative request can recompute a cancelled prefix.
                value, = await asyncio.gather(prefix, return_exceptions=True)''')
    assert s!=orig
    s=s.replace('''            if self._spec_task is not None:
                self._prefix_task = None
        # Detach''','''            if self._spec_task is not None and self._prefix_task.done():
                self._prefix_task = None
        # Detach''')
    patch=Path('asr/prefix_cancel.patch');text=''.join(unified_diff(orig.splitlines(True),s.splitlines(True),'a/'+file,'b/'+file))
    if patch.exists():assert patch.read_text()==text
    else:patch.write_text(text)
    assemble('V','S',[str(patch),'asr/barge_semantic.patch'])
    write('V23','S23',APP_VARIANT='V')
    write('Vlog','V23',VAD_BARGE_ACOUSTIC_LOG=1,VAD_BARGE_SEMANTIC_LOG=1)
