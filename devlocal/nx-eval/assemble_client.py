"""Build a client-only revision. The server and model settings stay fixed."""
from assemble_safe import assemble,write
from integrate import files,Path
if __name__ == '__main__':
    assemble('X','W',['client/stream.patch'])
    old,new=[files(Path('apps')/p) for p in ('W','X')]
    assert old.keys()==new.keys() and [k for k in old if old[k]!=new[k]]==['web/index.html']
    write('X23','W23',APP_VARIANT='X')
