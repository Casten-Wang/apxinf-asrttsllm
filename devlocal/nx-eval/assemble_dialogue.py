"""Create independent native-role prompt candidates from the exact development probes."""
from pathlib import Path
from difflib import unified_diff
import sys
from assemble_safe import assemble, write
sys.path.insert(0,str(Path('llm').resolve()))
from history_probe import STYLES
from recall_modes import GUIDE

PROMPTS = dict(STYLES, G=GUIDE)

def build():
    f='gateway/session_orchestrator.py'
    before=Path('apps/Z',f).read_text()
    marker='        if os.environ.get("GW_SPEECH_STYLE") == "1" and system_prompt == DEFAULT_SYSTEM_PROMPT:'
    assert before.count(marker)==1
    # The system prompt is set once per session. Keep custom prompts intact.
    after=before.replace(marker, '''        if system_prompt == DEFAULT_SYSTEM_PROMPT:
            system_prompt = os.environ.get("GW_DIALOGUE_PROMPT") or system_prompt
'''+marker)
    delta=''.join(unified_diff(before.splitlines(True),after.splitlines(True),'a/'+f,'b/'+f))
    p=Path('llm/dialogue_prompt.patch')
    if p.exists():assert p.read_text()==delta
    else:p.write_text(delta)
    assemble('Dialog','Z',[str(p)])
    for style in ('C','R','S','W1','G','G1'):
        write('Dialog'+style,'Z23',APP_VARIANT='Dialog',GW_SPEECH_STYLE=0,
              GW_DIALOGUE_PROMPT=PROMPTS[style.rstrip('1')],
              GW_LLM_REPETITION_PENALTY='1.0' if style.endswith('1') else '1.05')
if __name__=='__main__':build()
