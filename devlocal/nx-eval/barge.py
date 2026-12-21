"""Create a separate candidate. Gate interruption only while a reply is active."""
import shutil,subprocess as sp,json
from pathlib import Path
app=Path('apps/H');shutil.copytree('apps/D',app,dirs_exist_ok=True)
sp.run(['patch','-p1','-f','-F','0','-d',str(app)],stdin=open('llm/gateway_kv_guard.patch'),check=True)
p=app/'gateway/session_orchestrator.py';p.with_suffix('.py.orig').unlink(missing_ok=True);s=p.read_text()
def replace(a,b):
 global s
 assert s.count(a)==1,(a,s.count(a));s=s.replace(a,b)
replace('        self._barge_min_frames = max(','''        self._barge_probe = None
        self._probe_barge = os.getenv("VAD_BARGE_INTENT") == "1"
        self._barge_min_frames = max(''')
replace('    def _reset_vad_buffers(self) -> None:', '''    def _clear_barge_probe(self) -> None:
        task, self._barge_probe = self._barge_probe, None
        if task is not None and not task.done():
            task.cancel()

    def _confirmed_barge(self) -> bool:
        # A partial transcript is an onset hint only. Never commit it to history
        # or submit it as the final text. Sustained speech bypasses this hint.
        if self._speech_frames == 11 and not self._barge_probe:
            audio = np.concatenate(self._speech_buf[-15:])
            if not self._edge_is_noise_like(audio)[0]:
                task = asyncio.create_task(self._spec_asr(audio))
                self._barge_probe = task
                self._bg_tasks.add(task)
                task.add_done_callback(self._bg_tasks.discard)
        task = self._barge_probe
        if task is None or not task.done() or task.cancelled():
            return False
        text = (task.result() or {}).get("text") or ""
        return bool(re.match(r"^(?:请|先|快|马上|你先|哎|喂|麻烦你)*"
                             r"(?:停|取消|暂停|等等|等一下|等会|换|别|不对|不要|打住|错了|重来|重新)",
                             text.strip()))

    def _reset_vad_buffers(self) -> None:
        self._clear_barge_probe()''')
replace('                self._speech_frames = 0\n                self._speech_buf.clear()', '''                self._clear_barge_probe()
                self._speech_frames = 0
                self._speech_buf.clear()
                self._buf_total_frames = 0''')
replace('            if not self._in_speech and self._speech_frames >= barge_need_frames:', '''            if not self._in_speech and barge_active and self._probe_barge:
                if self._confirmed_barge():
                    barge_need_frames = self.vad_onset_frames
            if not self._in_speech and self._speech_frames >= barge_need_frames:''')
replace('                    self._in_speech = True\n                    self._speech_start_ts', '''                    self._clear_barge_probe()
                    self._in_speech = True
                    self._speech_start_ts''')
replace('''                if len(self._speech_buf) > 4:
                    self._speech_buf.pop(0)
                    self._buf_total_frames = max(0, self._buf_total_frames - 1)''','''                if self._probe_barge:
                    self._clear_barge_probe()
                    # Expire *all* unconfirmed speech, even after long bursts.
                    del self._speech_buf[:-4]
                    self._buf_total_frames = len(self._speech_buf)
                elif len(self._speech_buf) > 4:
                    self._speech_buf.pop(0)
                    self._buf_total_frames = max(0, self._buf_total_frames - 1)''')
p.write_text(s);compile(s,str(p),'exec')
base=json.load(open('Du.json'));base.update(APP_VARIANT='H',VAD_BARGE_INTENT='1',VAD_BARGE_MIN_FRAMES='29',LLM_RESUME_AUDIO_MS='125',CLAUSE_FIRST_MAX_CHARS='7',CLAUSE_NEXT_SOFT_MIN_CHARS='9',VAD_TEXT_REQUEST_FRAMES='40',VAD_TEXT_NEUTRAL_FRAMES='46',EDGE_TTS_PREBUFFER_MS='100')
Path('H.json').write_text(json.dumps(base,indent=2))
