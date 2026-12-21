from pathlib import Path
s=Path('apps/B/gateway/session_orchestrator.py').read_text()
def replace(a,b,count=1):
    global s
    assert s.count(a)==count,(a,s.count(a));s=s.replace(a,b)
replace('import socket\n','import socket\nimport uuid\n')
replace('        self.system_prompt = system_prompt','''        self._use_kv = os.environ.get("APXINF_LLM_KV_REUSE") == "1"
        self._kv_id = uuid.uuid4().hex
        self._kv_turn = 0
        self._resume_audio_ms = max(0, int(os.environ.get("LLM_RESUME_AUDIO_MS", "0")))
        self.system_prompt = system_prompt''')
replace('            self.history = [{"role": "system", "content": self.system_prompt}]','''            self._kv_id = uuid.uuid4().hex
            self._kv_turn = 0
            self.history = [{"role": "system", "content": self.system_prompt}]''')
replace('    def _pause_llm(self) -> bool:', '''    def _kv_request(self) -> Dict[str, Any]:
        # Allocate per HTTP request including discarded speculation. A gap
        # causes a cache miss, never reuse the state of a cancelled request.
        if not self._use_kv:
            return {}
        self._kv_turn += 1
        return {"kv_session_id": self._kv_id, "kv_turn": self._kv_turn,
                "kv_reset": self._kv_turn == 1}

    def _pause_llm(self) -> bool:''')
for name in ('spec.shadow_history','self.history'):
    key='"messages": '+name+',';replace(key,key+'\n'+(' '* (12 if name.startswith('spec') else 16))+'**self._kv_request(),')
replace('''        if len(hist) > 21:
            hist = [hist[0]] + hist[-20:]''','''        turns = min(32, max(1, int(os.environ.get("GW_HISTORY_TURNS", "10"))))
        if len(hist) > 2 * turns + 1:
            hist = [hist[0]] + hist[-2 * turns:]''')
replace('        return [system_msg] + rest','''        while rest and rest[0].get("role") == "assistant":
            rest.pop(0)
        return [system_msg] + rest''')
a=s.index('        if len(self.history) > 21:');b=s.index('    async def _run_llm_and_tts',a);s=s[:a]+'''        self.history = self._trim_history_copy(self.history, budget_chars)

'''+s[b:]
replace('                                audio_parts.append(pcm)\n','''                                audio_parts.append(pcm)
                                # Give TTS a head start, then let the LLM prepare
                                # the following phrase before the current one ends.
                                if (held and self._resume_audio_ms and self._llm_paused
                                        and sum(map(len, audio_parts)) * 500 >= sr * self._resume_audio_ms):
                                    self._resume_llm()
                                    held = False
''',2)
replace('        if had_active:\n            self._active_task.cancel()', '''        if had_active:
            self._kv_id = uuid.uuid4().hex
            self._kv_turn = 0
            self._active_task.cancel()''')
replace('        if not already:\n            spec.state = SPEC_S4_DISCARDING','''        if not already:
            if spec.llm_task is not None:
                self._kv_id = uuid.uuid4().hex
                self._kv_turn = 0
            spec.state = SPEC_S4_DISCARDING''')
replace('                    held_sil = bytearray()','''                    held_sil = bytearray()
                    stream_quiet = os.environ.get("TTS_STREAM_QUIET") == "1"''')
replace('''                                    if (
                                        cap_windows > 0
                                        and len(held_sil) < cap_windows * win_bytes
                                    ):
                                        held_sil.extend(w)''','''                                    if stream_quiet:
                                        # Forward a bounded natural pause without waiting
                                        # for the next voiced frame. On a tail abort this
                                        # may forward up to gap_cap_ms of additional silence.
                                        if tail_sil_ms <= cap_windows * win_ms:
                                            out.extend(w)
                                    elif len(held_sil) < cap_windows * win_bytes:
                                        held_sil.extend(w)''')
replace('        add(clean)\n        if clean:', '''        if os.environ.get("TTS_INNER_PAUSE") == "1" and clean:
            # Keep an internal sentence end from being interpreted as EOS.
            # Only change prosody for the audio model, preserve subtitles.
            add(re.sub(r"[。！？!?]+", "，", clean[:-1]) + clean[-1])
        add(clean)
        if clean:''')
replace('        self.system_prompt = system_prompt','''        if os.environ.get("GW_VOICE_BRIEF") == "1" and system_prompt == DEFAULT_SYSTEM_PROMPT:
            system_prompt += (
                "日常问题用一到两句直接回答，用户要求详细说明或指定句数时按要求回答。"
                "记住用户在本次对话中提供的信息，以最新更正为准。"
                "没有工具执行结果时，不要声称已操作设备或已完成现实任务。"
            )
        self.system_prompt = system_prompt''')
Path('apps/C/gateway/session_orchestrator.py').write_text(s)
