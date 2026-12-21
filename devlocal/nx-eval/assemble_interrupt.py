"""Build isolated interrupt variants from the two Release10 configurations."""
from assemble_release10 import assemble,check,write
if __name__=='__main__':
    check('apps/Release10/gateway/session_orchestrator.py','480248aaf0332fa271325f691806f5fce157f48790a52979387a8193a60932ad')
    assemble('Interrupt','Release10',['dialogue/interrupt/ack.patch'])
    for parent in ('F10','C10'):
        write(parent[0]+'11',parent,APP_VARIANT='Interrupt',GW_BARGE_REPLY=1)
