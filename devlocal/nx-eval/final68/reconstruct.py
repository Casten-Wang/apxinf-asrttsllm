"""Reconstruct raw worker chunk timelines from t12-j67 voice.jsonl + tts.log + wavs."""
import json, wave, re, math, itertools
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
RUN = ROOT / 'devlocal/nx-eval/runs/t12-j67'
WIN = 120  # 5ms at 24k
PREROLL_WIN = 6  # 30ms
CAP_WIN_DEFAULT = 36  # 180ms
STALL_WIN = 240  # 1200ms
SR = 24000

def parse_tts_log():
    lines = (RUN/'tts.log').read_text(errors='ignore').splitlines()
    reqs=[]; last_prompt=None
    for ln,line in enumerate(lines,1):
        m=re.search(r'\[qwen3-tts\] prompt=.*frames=(\d+).*first_chunk=([\d.]+)ms', line)
        if m: last_prompt=(int(m.group(1)), float(m.group(2)))
        m=re.search(r"\[q3tts\] text=(.*?) chunks=(\d+) first=([\d.]+)ms total=([\d.]+)ms complete=(\w+)", line)
        if m:
            reqs.append(dict(kind='ok', text=m.group(1), chunks=int(m.group(2)),
                             first=float(m.group(3)), total=float(m.group(4)),
                             frames=last_prompt[0], first_worker=last_prompt[1], line=ln))
            last_prompt=None
        m=re.search(r'\[q3tts\] gateway stop=(\S+) chunks=(\d+) total=([\d.]+)ms', line)
        if m:
            reqs.append(dict(kind='gwstop', stop=m.group(1), chunks=int(m.group(2)),
                             total=float(m.group(3)), frames=None, first=None, first_worker=None, line=ln))
            last_prompt=None
        m=re.search(r'\[q3tts\] request failed: (.*)', line)
        if m:
            reqs.append(dict(kind='fail', error=m.group(1), chunks=None, total=None, frames=None,
                             first=None, first_worker=None, line=ln))
            last_prompt=None
    return reqs

def raw_chunk_windows(frames):
    rem=frames; out=[]; first=min(2, rem); out.append(first*16); rem-=first
    while rem>0:
        n=min(3, rem); out.append(n*16); rem-=n
    return out

# Chunk transition DP.
# state = (trimming, tail_sil_win, lead_cap_win)
# output O is list of bool active windows.
# Return list of (out_state, raw_active_list). Prefer deterministic order.
from functools import lru_cache

def chunk_transitions(in_state, D, O, cap_win=CAP_WIN_DEFAULT, stall_win=STALL_WIN):
    trimming, tail, leadcap = in_state
    O = tuple(O)
    # DP over raw index i, output index j, state(trimming, tail, leadcap)
    # Keep one predecessor to reconstruct raw actives. State space small.
    # Use iterative dict keyed (j,trimming,tail,leadcap)->(i, prev_key, raw_act)
    # tail capped at stall_win+1
    start=(0,trimming,tail,leadcap)
    layer={start: None}  # key->(prev_key, chosen_active)
    for i in range(D):
        nxt={}
        for key in layer:
            j,tr,ts,lc=key
            # try inactive raw window
            if tr:
                nlc=min(lc+1, PREROLL_WIN)
                # emits nothing
                if j <= len(O):
                    nk=(j,True,ts,nlc)
                    if nk not in nxt: nxt[nk]=(key,False)
            else:
                nts=ts+1
                if nts < stall_win:
                    if nts <= cap_win:
                        # emits inactive -> must match O[j]==False
                        if j < len(O) and O[j] is False:
                            nk=(j+1,False,nts,lc)
                            if nk not in nxt: nxt[nk]=(key,False)
                    else:
                        # dropped
                        nk=(j,False,nts,lc)
                        if nk not in nxt: nxt[nk]=(key,False)
            # try active raw window
            if tr:
                # emits leadcap inactive then active
                if j+lc < len(O) and O[j:j+lc] == (False,)*lc and O[j+lc] is True:
                    nk=(j+lc+1,False,0,lc)
                    if nk not in nxt: nxt[nk]=(key,True)
            else:
                if j < len(O) and O[j] is True:
                    nk=(j+1,False,0,lc)
                    if nk not in nxt: nxt[nk]=(key,True)
        layer=nxt
        if not layer: break
    sols=[]
    for key in layer:
        j,tr,ts,lc=key
        if j != len(O): continue
        # reconstruct
        raw=[False]*D; k=key
        for i in range(D,0,-1):
            prev,act=layer_at= None,None
            # need layers history; redo simpler below
        sols.append(key)
    # For reconstruction we need history; rerun with parent chain stored per step.
    return _chunk_transitions_full(in_state,D,O,cap_win,stall_win)

def _chunk_transitions_full(in_state, D, O, cap_win, stall_win, max_sols=4):
    trimming, tail, leadcap = in_state
    O=tuple(O)
    # layers[i] maps key -> (prev_key, act)
    layers=[{(0,trimming,tail,leadcap): None}]
    for i in range(D):
        prev_layer=layers[-1]; nxt={}
        for key in prev_layer:
            j,tr,ts,lc=key
            # inactive
            if tr:
                nlc=min(lc+1, PREROLL_WIN)
                nk=(j,True,ts,nlc)
                if nk not in nxt: nxt[nk]=(key,False)
            else:
                nts=ts+1
                if nts < stall_win:
                    if nts <= cap_win:
                        if j < len(O) and O[j] is False:
                            nk=(j+1,False,nts,lc)
                            if nk not in nxt: nxt[nk]=(key,False)
                    else:
                        nk=(j,False,nts,lc)
                        if nk not in nxt: nxt[nk]=(key,False)
            # active
            if tr:
                if j+lc < len(O) and all(O[j+k] is False for k in range(lc)) and O[j+lc] is True:
                    nk=(j+lc+1,False,0,lc)
                    if nk not in nxt: nxt[nk]=(key,True)
            else:
                if j < len(O) and O[j] is True:
                    nk=(j+1,False,0,lc)
                    if nk not in nxt: nxt[nk]=(key,True)
        layers.append(nxt)
    out=[]
    for key in layers[-1]:
        j,tr,ts,lc=key
        if j != len(O): continue
        raw=[False]*D; k=key
        for i in range(D,0,-1):
            prev,act=layers[i][k]
            raw[i-1]=act; k=prev
        out.append((key,raw))
        if len(out)>=max_sols: break
    return out

def read_packets(row):
    w=wave.open(str(RUN/f"turns12_{row['id']}.wav"),'rb'); raw=w.readframes(w.getnframes()); w.close()
    x=np.frombuffer(raw,'<i2').astype(np.float32)/32768
    off=0; pk=[]
    for t,ep,blen in row['timeline']:
        n=blen//2
        seg=x[off//2:off//2+n]; off+=blen
        nw=n//WIN
        rms=np.sqrt(np.mean(seg[:nw*WIN].reshape(nw,WIN)**2,axis=1))
        act=(rms>0.010).tolist()
        # ignore remainder if any (none expected)
        pk.append(dict(t=t, dur=n/SR*1000.0, act=act, n=n))
    return pk

def assign_chunks(in_state, Ds, pkts, cap_win=CAP_WIN_DEFAULT, first_merged=False):
    """Find chunk assignment: each chunk gets None (empty) or packet index; first_merged splits pkt0 across chunks 0,1."""
    K=len(Ds); M=len(pkts)
    # precompute transitions
    trans={}
    def get_tr(state, d, o):
        key=(state,d,tuple(o))
        if key not in trans:
            raw_sols=_chunk_transitions_full(state,d,o,cap_win,STALL_WIN)
            trans[key]=[((st[1],st[2],st[3]), raw) for st,raw in raw_sols]
        return trans[key]
    # special handling for merged first packet: split pkt0 into chunk0/chunk1 outputs; chunk0 output length s, chunk1 len(pkt0)-s
    # We'll just try all split s and then assign remaining packets to chunks 2..K-1.
    solutions=[]
    if first_merged:
        O0_all=pkts[0]['act']; rest=pkts[1:]
        for s in range(0, len(O0_all)+1):
            Oa=O0_all[:s]; Ob=O0_all[s:]
            if len(Ob)>Ds[1]: continue
            # try state transitions
            for st1,raw0 in get_tr(in_state, Ds[0], Oa):
                for st2,raw1 in get_tr(st1, Ds[1], Ob):
                    # assign rest to chunks 2..K-1
                    sub=assign_linear(st2, Ds[2:], rest, get_tr)
                    for st_end, mapping, raws in sub:
                        mp=[0,0]+[None if m is None else m+1 for m in mapping]
                        solutions.append((st_end, [(i,r) for i,r in enumerate([raw0,raw1]+list(raws))], mp))
        # choose solution with lowest cost? prefer largest? we'll return all limited
        return solutions
    else:
        for st_end, mapping, raws in assign_linear(in_state, Ds, pkts, get_tr):
            solutions.append((st_end, list(enumerate(raws)), mapping))
        return solutions

def assign_linear(state, Ds, pkts, get_tr):
    K=len(Ds); M=len(pkts)
    # recursive DP with memo over (k, j, state)
    from functools import lru_cache
    @lru_cache(maxsize=None)
    def rec(k,j,state):
        if k==K:
            return [((state, (), ())) ] if j==M else []
        res=[]
        # option empty chunk
        for st2,raw in get_tr(state, Ds[k], ()):
            for sub in rec(k+1,j,st2):
                st_end, m2, r2=sub
                res.append((st_end, (None,)+m2, (raw,)+r2))
        # option assign next packet
        if j<M:
            for st2,raw in get_tr(state, Ds[k], pkts[j]['act']):
                for sub in rec(k+1,j+1,st2):
                    st_end, m2, r2=sub
                    res.append((st_end, (j,)+m2, (raw,)+r2))
        return res[:8]  # limit
    return rec(0,0,state)

if __name__=='__main__' and len(__import__('sys').argv)==1:
    reqs=parse_tts_log(); rows=[json.loads(l) for l in open(RUN/'voice.jsonl')]
    ri=0
    for row in rows:
        pk=read_packets(row)
        done=[(t,e) for t,e in row['events'] if e.get('type')=='tts_clause']
        pidx=0
        for t,e in done:
            ci=e['clause_idx']; attempts=e.get('attempts',1); audio_ms=e['audio_ms']
            cp=[]; tot=0
            while pidx<len(pk) and tot<audio_ms-0.05:
                cp.append(pk[pidx]); tot+=pk[pidx]['dur']; pidx+=1
            rqs=[]
            for a in range(attempts):
                rqs.append(reqs[ri]); ri+=1
            ok=[rq for rq in rqs if rq['kind']=='ok'][0]
            Ds=raw_chunk_windows(ok['frames'])
            # detect merged first packet: first turn audio (clause0 of row, first packet) and len(cp)<K and cp[0]['dur'] > Ds[0]*5
            first_audio = (ci==0 and row['timeline'] and abs(cp[0]['t']-row['timeline'][0][0])<1e-6)
            merged = first_audio and len(cp)<len(Ds) and cp[0]['dur'] > Ds[0]*5.0 + 1e-6
            # also first packet could exceed D0*5 due to preroll carried from chunk0 silence (like q00 c1 p270>160) not merge! Need detect via solutions and packet arrival timing.
            sols=assign_chunks((True,0,0), Ds, cp, first_merged=merged)
            print(f"{row['id']} c{ci} {e['text']!r} K={len(Ds)} M={len(cp)} merged={merged} sols={len(sols)}")
            if not sols:
                # try non-merged
                sols=assign_chunks((True,0,0), Ds, cp, first_merged=False)
                print('   retry nonmerged sols',len(sols))
            if sols:
                st_end, mapping, raws=sols[0]
                print('   mapping', mapping, 'state_end',st_end)
            else:
                print('   NO SOLUTION Ds',Ds,'durs',[p['dur'] for p in cp])

# --- Build structured reconstruction ---
def reconstruct_all(verbose=False):
    reqs=parse_tts_log(); rows=[json.loads(l) for l in open(RUN/'voice.jsonl')]
    ri=0; out=[]
    for row in rows:
        pk=read_packets(row)
        done=[(t,e) for t,e in row['events'] if e.get('type')=='tts_clause']
        pidx=0; clauses=[]
        for t,e in done:
            ci=e['clause_idx']; attempts=e.get('attempts',1); audio_ms=e['audio_ms']
            cp=[]; tot=0
            while pidx<len(pk) and tot<audio_ms-0.05:
                cp.append(pk[pidx]); tot+=pk[pidx]['dur']; pidx+=1
            rqs=[]
            for a in range(attempts):
                rqs.append(reqs[ri]); ri+=1
            ok=[rq for rq in rqs if rq['kind']=='ok'][0]
            Ds=raw_chunk_windows(ok['frames'])
            first_audio = (ci==0 and row['timeline'] and abs(cp[0]['t']-row['timeline'][0][0])<1e-6)
            merged = first_audio and len(cp)<len(Ds) and cp[0]['dur'] > Ds[0]*5.0 + 1e-6
            sols=assign_chunks((True,0,0), Ds, cp, first_merged=merged)
            if not sols:
                merged=False
                sols=assign_chunks((True,0,0), Ds, cp, first_merged=False)
            if not sols:
                print('NO SOLUTION',row['id'],ci,e['text'],Ds,[p['dur'] for p in cp]); raise SystemExit(1)
            st_end, pairs, mp = sols[0]
            raws=[r for k,r in pairs]
            # Determine chunk outputs and packet->chunks by replaying gateway per chunk? Use mapping mp:
            # For merged branch mp has 0,0,...; chunk0/1 output from DP not directly stored. Instead re-solve outputs:
            # We know total emitted packet windows; for each chunk, its output is what gateway emits from raw chunk under state.
            # Simulate forward gateway per chunk to get output windows.
            chunk_outs=[]; st=(True,0,0)
            for k,r in enumerate(raws):
                # forward simulate chunk
                o,st2=forward_chunk(st,r,CAP_WIN_DEFAULT,STALL_WIN)
                chunk_outs.append(o); st=st2
            # sanity: concatenated chunk_outs must equal concatenation of packet act lists (in order)
            cat=[w for o in chunk_outs for w in o]
            pkcat=[w for p in cp for w in p['act']]
            if cat != pkcat:
                print('MISMATCH',row['id'],ci,len(cat),len(pkcat))
            clauses.append(dict(idx=ci,text=e['text'],done_t=t,tts_ms=e['tts_ms'],audio_ms=audio_ms,
                                attempts=attempts,reqs=rqs,ok=ok,Ds=Ds,raws=raws,chunk_outs=chunk_outs,
                                packets=cp,merged=merged))
        out.append(dict(row=row,clauses=clauses))
    return out

def forward_chunk(state, raw, cap_win=CAP_WIN_DEFAULT, stall_win=STALL_WIN):
    tr,tail,lc=state; out=[]
    for act in raw:
        if act:
            if tr:
                out.extend([False]*lc)
                out.append(True)
                tr=False; tail=0; lc=0
            else:
                out.append(True); tail=0
        else:
            if tr:
                lc=min(lc+1,PREROLL_WIN)
            else:
                tail+=1
                if tail < stall_win and tail <= cap_win:
                    out.append(False)
    return out,(tr,tail,lc)

def summarize():
    data=reconstruct_all()
    for t in data:
        rid=t['row']['id']
        for c in t['clauses']:
            raws=c['raws']; outs=c['chunk_outs']; pk=c['packets']
            # chunk active counts
            ra=' '.join(f"{sum(r)}/{len(r)}" for r in raws)
            oa=' '.join(f"{len(o)}" for o in outs)
            print(f"{rid} c{c['idx']} K={len(raws)} pk={len(pk)} raw_act={ra} out_len={oa} pkt_durs={[round(p['dur']) for p in pk]} pkt_t={[round(p['t'],1) for p in pk]}")
if __name__=='__main__' and len(__import__('sys').argv)>1 and __import__('sys').argv[1]=='sum':
    summarize()
