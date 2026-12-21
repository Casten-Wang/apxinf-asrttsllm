"""Build a byte-pinned L56 patch, check the copy, or submit via the original safety runner."""
import difflib,sys,json
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from final47 import ablate as a
G='gateway/session_orchestrator.py'
PATCH=P(__file__).resolve().with_suffix('.patch')
a.ARMS['L56']=('Late56','TTS_LATE_ONSET_RETRY',str(PATCH.with_suffix('')),P(G).name)

def build():
    edge,prior=[P('apps',v,G) for v in ['Edge28','Late47']]
    assert a.digest(edge)=='4c208f6f06677a22725aa469d8ad461b3050d34d3f3d070f6a6156b8003ce37f'
    assert a.digest(prior)=='c69e43ae38d16ff7ec747b0afe56dc39ee10fb450a08afd4625028e2fd71b4d8'
    src=prior.read_bytes().decode()
    def inject(old,new,count=1):
        nonlocal src
        assert src.count(old)==count,old
        src=src.replace(old,new)
    inject('        self.adopted_ts: Optional[float] = None','        self.adopted_ts: Optional[float] = None\n        self.adopted_epoch: Optional[int] = None')
    inject('        spec.state = SPEC_S3_ADOPTED','        spec.state = SPEC_S3_ADOPTED\n        spec.adopted_epoch = epoch')
    inject('                            meta=spec_clause_meta if spec_robust_mode else None,','                            meta=spec_clause_meta if spec_robust_mode else None,\n                            owner=spec,')
    inject('        meta: Optional[Dict[str, Any]] = None,','        meta: Optional[Dict[str, Any]] = None,\n        *, owner: Optional[SpecTurn] = None,',2)
    inject('self._tts_stream_clause_robust(clause, epoch, clause_idx, meta=meta)','self._tts_stream_clause_robust(clause, epoch, clause_idx, meta=meta, owner=owner)')
    inject('    async def _tts_stream_clause_robust(','''    def _tts_retry_current(self, epoch: int, owner: Optional[SpecTurn]) -> bool:
        # The producer keeps its original shadow epoch across adoption. A
        # replacement, unadopted shadow or cancelled child cannot extend it.
        task = asyncio.current_task()
        if task is None or getattr(task, "cancelling", lambda: 0)():
            return False
        if owner is None:
            return self.epoch == epoch
        return (self._spec_alive(owner) and owner.state == SPEC_S3_ADOPTED
                and owner.live and owner.epoch == epoch and owner.tts_task is task
                and owner.adopted_epoch == self.epoch)

    async def _tts_stream_clause_robust(''')
    inject('                if late_retry and attempt == len(candidates) - 1 and epoch == self.epoch:', '''                if late_retry and attempt == len(candidates) - 1:
                    # Deliver pending cancellation before opening another socket,
                    # including on Python versions without Task.cancelling().
                    await asyncio.sleep(0)
                    late_retry = self._tts_retry_current(epoch, owner)
                if late_retry and attempt == len(candidates) - 1:''')
    inject('                    meta["late_onset_retry"] = True','''                    meta["late_onset_retry"] = True
                    print("[gw-tts] late-retry clause=%d adopted=%d budget_ms=880"
                          % (clause_idx, int(owner is not None)), flush=True)''')
    patch=''.join(difflib.unified_diff(edge.read_bytes().decode().splitlines(True),src.splitlines(True),'a/'+G,'b/'+G)).encode()
    if not PATCH.exists():
        with PATCH.open('xb') as f:f.write(patch)
    assert PATCH.read_bytes()==patch
    if not P('apps/Late56').exists():a.prepare('L56')
    assert P('apps/Late56',G).read_bytes()==src.encode()
    assert json.loads(P('L56.json').read_bytes())==dict(json.loads(P('L47.json').read_bytes()),APP_VARIANT='Late56')
    for v in ('Edge28','Late56'):
        root=P('apps',v);h={p.relative_to(root):a.digest(p) for p in root.rglob('*') if p.is_file() and p.suffix!='.pyc'}
        h.pop(P(G))
        if v=='Edge28':baseline=h
        else:assert h==baseline
if __name__=='__main__':
    assert __debug__
    build()
    if sys.argv[1:]==['run']:
        a.call('python3','-B','-W','error','final56/test_late.py')
        a.run('L56')
    elif sys.argv[1:]==['review']:
        a.check('L56')
        from final50 import clauses as c
        c.PREFIX['L56']='late56';c.READS['L56']='rbLate56'
        sys.argv=['clauses.py','reports/clauses50Late56','--arms','L47','L56']
        if P('runs/rb32F/readback.jsonl').exists():sys.argv+=['--read','rb32F']
        c.main()
    else:assert not sys.argv[1:]
