"""Recreate the two isolated variants. No change to B or service defaults."""
from assemble_safe import assemble
from trials import write
from hashlib import sha256
from pathlib import Path

def check(path, expected):
    actual=sha256(Path(path).read_bytes()).hexdigest()
    if actual!=expected: raise ValueError((path,actual))

if __name__=='__main__':
    patches=['tts/cap_review/'+n+'.patch' for n in ['math','delivery']]
    check(patches[0],'3ca82f6794ae1344d94d241db1c4f96fbae7adf1c216cb6cce93f69b929dea1b')
    check(patches[1],'18fd2c3b9a90fefbc7ece50c5b16c2458c50c95ea909c0f8092c415bd8797689')
    assemble('Release10','Cap',patches)
    check('apps/Release10/gateway/session_orchestrator.py','480248aaf0332fa271325f691806f5fce157f48790a52979387a8193a60932ad')
    check('apps/Release10/gateway/clause_splitter.py','b765ca699d96bb37bcae36bbdd1ba6f596ad283e60a9adc1f6c9b17196800d7e')
    for arm,parent in [('C10','CapP'),('F10','Flow')]:write(arm,parent,APP_VARIANT='Release10')
