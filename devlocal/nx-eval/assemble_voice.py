"""Create separately reproducible Mandarin voice options without editing a running arm."""
from pathlib import Path
from difflib import unified_diff
from assemble_safe import assemble,write
import sys

def options():
    file='gateway/session_orchestrator.py'
    source=Path('apps/N',file).read_text()
    def replace(text,a,b):
        assert text.count(a)==1, a
        return text.replace(a,b)
    s=replace(source,'        self.system_prompt = system_prompt','''        if os.environ.get("GW_SPEECH_STYLE") == "1" and system_prompt == DEFAULT_SYSTEM_PROMPT:
            system_prompt = (
                "你是中文语音助手。直接用口语回答，通常一句话，不加客套或追问。"
                "按用户要求的句数和详略作答。记住对话里的事实，以最新更正为准。"
                "用户要求停止或等候时，简短确认后停下。听不清时请对方重复。"
                "你没有联网查询或控制设备的工具，不能声称已经执行。"
            )
        self.system_prompt = system_prompt''')
    s=replace(s,'        if core.startswith(request_starts):','''        if os.getenv("VAD_COMPLETE_COMMAND") == "1" and core.startswith(request_starts):
            # Closed verb complements tolerate a shorter wait than arbitrary
            # requests. Keep lists, fronted conditions and bare objects slow.
            if re.search(r"(?:打开|关掉|关闭|开启|暂停|停止|继续|取消|记下|记住|调高|调低|静音|恢复|重播|重来|读一遍|再说一次)(?:一下|吧)?$", core):
                return "command", min(30, self._text_ep_request_frames)
        if core.startswith(request_starts):''')
    a='''            add(re.sub(r"[。！？!?]+", "，", clean[:-1]) + clean[-1])'''
    s=replace(s,a,'''            merged = re.sub(r"[。！？!?]+", "，", clean[:-1]) + clean[-1]
            add(merged)
            if os.getenv("TTS_KEEP_JOINED") == "1" and merged != clean:
                # A retry with a restored full stop can end before the second
                # phrase. Keep the whole payload and vary only its ending.
                core = merged[:-1].rstrip("，、；：,;: ")
                if core:
                    for mark in ("！", "。", "，。", "。，。"): add(core + mark)
                    return out''')
    p=Path('tts/extra/speak.patch');v=''.join(unified_diff(source.splitlines(True),s.splitlines(True),'a/'+file,'b/'+file))
    if p.exists():assert p.read_text()==v
    else:p.write_text(v)
    return str(p)

def build(name,notice):
    patches=[options()]
    if notice:patches.append('tts/extra/history_audio.patch')
    assemble(name,'N',patches)
    write(name+'23','N23',APP_VARIANT=name,TTS_HISTORY_AUDIO_NOTICE=int(notice),TTS_KEEP_JOINED=1,
          GW_VOICE_BRIEF=0,GW_SPEECH_STYLE=1,VAD_COMPLETE_COMMAND=1,CLAUSE_FIRST_MAX_CHARS=6,
          VAD_TEXT_REQUEST_FRAMES=40,VAD_TEXT_NEUTRAL_FRAMES=46,EDGE_TTS_PREBUFFER_MS=150,
          APXINF_LLM_KV_REUSE=0,APXINF_MINICPM5_PREFILL_LIVE_BUCKETS=1)
if __name__=='__main__':
    if sys.argv[1]=='P':build('P',False)
    elif sys.argv[1]=='Q':build('Q',True)
    else:raise ValueError(sys.argv[1])
