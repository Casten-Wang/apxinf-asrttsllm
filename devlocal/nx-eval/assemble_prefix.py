"""Try one session-local 28 s ASR prefix while the speaker continues talking."""
from difflib import unified_diff
from assemble_safe import assemble,write,Path

def build():
    filename='gateway/session_orchestrator.py'
    orig=(Path('apps/R')/filename).read_text();s=orig
    def change(a,b):
        nonlocal s
        assert s.count(a)==1,a
        s=s.replace(a,b)
    a='        self._asr_long_turn = os.environ.get("ASR_LONG_TURN") == "1"'
    change(a,a+'''
        self._prefix_enabled = self._asr_long_turn and os.getenv("ASR_EARLY_PREFIX") == "1"
        self._prefix_task = None''')
    a='    async def _post_asr(self, audio_s16: np.ndarray) -> Dict[str, Any]:'
    change(a,'''    def _discard_prefix(self) -> None:
        task = getattr(self, "_prefix_task", None)
        self._prefix_task = None
        if task is not None and not task.done():
            task.cancel()

    def _start_prefix(self) -> None:
        # Only after the turn already needs two ASR calls. Never finalize or
        # start the language model using just the prefix. Keep only one result.
        if self._prefix_task is not None or self._spec_task is not None:
            return
        n = 28 * 16000
        if len(self._speech_buf) * self.td.hop_size < n:
            return
        audio = np.concatenate(self._speech_buf)[:n]
        cut = self._asr_valley(audio)
        # Do not anchor a future segment boundary in continuous speech.
        if np.mean(np.square(audio[cut-640:cut+640], dtype=np.float64)) > 180**2:
            return
        pcm = audio[:cut].copy()
        async def recognize():
            try:
                started = time.perf_counter()
                data = await self._post_asr_chunk(pcm)
                if (data.get("text") or "").strip() and data.get("stopped_reason") == "eos":
                    return pcm, data, round((time.perf_counter()-started)*1000,2)
            except Exception:
                pass
            return None
        task = self._prefix_task = asyncio.create_task(recognize())
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    async def _post_asr(self, audio_s16: np.ndarray, prefix=None) -> Dict[str, Any]:''')
    change('            cut = self._asr_valley(audio_s16)', '''            cached = None
            if prefix is not None:
                # A speculative tail may be cancelled and relaunched on a pause.
                # Its cancellation must not cancel the shared immutable prefix.
                value, = await asyncio.gather(asyncio.shield(prefix), return_exceptions=True)
                if isinstance(value, tuple) and np.array_equal(value[0], audio_s16[:len(value[0])]):
                    cached = value
            cut = len(cached[0]) if cached else self._asr_valley(audio_s16)''')
    change('''            # No overlap, detached tasks, or cross-turn state. A cancellation
            # interrupts the current request and never queues the other half.''','''            # No overlap. The second request always consumes the full suffix.''')
    change('                data = await self._post_asr_chunk(part)','''                reuse = cached is not None and not segments
                data = cached[1] if reuse else await self._post_asr_chunk(part)''')
    change('                    "samples": len(part),','''                    "samples": len(part),
                    **({"early_prefix_ms": cached[2]} if reuse else {}),''')
    change('    async def _spec_asr(self, audio_s16: np.ndarray) -> Optional[Dict[str, Any]]:', '    async def _spec_asr(self, audio_s16: np.ndarray, prefix=None) -> Optional[Dict[str, Any]]:')
    change('            data = await self._post_asr(audio_s16)\n','            data = await self._post_asr(audio_s16, prefix) if prefix is not None else await self._post_asr(audio_s16)\n')
    change('asyncio.create_task(self._spec_asr(audio_s16))','asyncio.create_task(self._spec_asr(audio_s16, self._prefix_task))')
    change('        self._speech_buf.clear()\n        self._in_speech = False','        self._discard_prefix()\n        self._speech_buf.clear()\n        self._in_speech = False')
    change('            await self._cancel_active("client_barge_in")','            self._discard_prefix()\n            await self._cancel_active("client_barge_in")')
    change('            if self._speech_frames >= self.max_speech_frames:', '''            if (self._prefix_enabled and self._in_speech
                    and (len(self._speech_buf)-1)*self.td.hop_size < 28*16000 <= len(self._speech_buf)*self.td.hop_size):
                self._start_prefix()
            if self._speech_frames >= self.max_speech_frames:''')
    change('        silence_at_finalize = self._silence_frames','''        silence_at_finalize = self._silence_frames
        # Transfer only a completed prefix to a final request. Pending work is
        # cancelled at reset unless a provisional request already owns it.
        if self._prefix_task is not None and len(audio_s16) >= 28 * 16000:
            if self._spec_task is None and self._prefix_task.done():
                self._spec_task = asyncio.create_task(self._spec_asr(audio_s16, self._prefix_task))
            if self._spec_task is not None:
                self._prefix_task = None''')
    patch=Path('asr/early_prefix.patch');text=''.join(unified_diff(orig.splitlines(True),s.splitlines(True),'a/'+filename,'b/'+filename))
    if patch.exists():assert patch.read_text()==text
    else:patch.write_text(text)
    assemble('S','R',[str(patch)])
    write('S23','R23',APP_VARIANT='S',ASR_EARLY_PREFIX=1)
if __name__=='__main__':build()
