"""Make an isolated, opt-in no-action voice assistant for the offline NX."""
from assemble_safe import assemble, write

if __name__=='__main__':
    assemble('Cap','Dialog',['dialogue/capability/no_tool.patch'])
    write('CapP','ZP',APP_VARIANT='Cap',GW_NO_TOOL_REPLY=1)
