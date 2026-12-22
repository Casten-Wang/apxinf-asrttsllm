import json,sys
FIRST=[0,5,8,10,12,16,18,20,23,26,29,31]

def sim(e,target):
    lead=e['lead10']; floor=e['floor_ms']; wc=e['wall_c4']; chunks=e['chunks']
    # cumulative audio at wc
    endms=None
    for wt,cum in chunks:
        if abs(wt-wc)<1e-6:
            endms=cum; break
    if endms is None:
        # find first chunk with wall >= wc? wc matches one exactly
        raise Exception((e['i'],wc,chunks))
    first_pkt=endms-floor
    t0=wc
    # prebuffer release
    if first_pkt>=target-1e-9:
        rel=t0
    else:
        deadline=t0+(target-first_pkt)
        # find next chunk arrival after wc
        nxt=None
        for wt,cum in chunks:
            if wt>wc+1e-6:
                nxt=(wt,cum); break
        if nxt and nxt[0]<=deadline+1e-9:
            rel=nxt[0]
            # at rel, buffer includes next chunk audio up to cum
            first_pkt=nxt[1]-floor
        else:
            rel=deadline
    # playout after release: initial buffered audio ends at first_pkt duration
    end=rel+first_pkt
    # remaining chunks after the one included (all chunks whose cum > floor+first_pkt)
    minm=None; worst=None
    for wt,cum in chunks:
        if cum<=floor+first_pkt+1e-6: continue
        # determine duration of this chunk from previous cum
        prev=0
        for wt2,c2 in chunks:
            if c2<cum: prev=c2
        dur=cum-prev
        # if this chunk was already included? skip if wt <= rel and cum <= floor+first_pkt
        if wt<=rel+1e-6 and cum<=floor+first_pkt+1e-6: continue
        m=end-wt
        if minm is None or m<minm:
            minm=m; worst=(wt,cum,m)
        if m<0:
            # underrun; playout restarts at wt (guard would fill)
            end=wt+dur
        else:
            end=end+dur
    onset=rel+max(0,lead-floor) if floor<=lead else rel+(min(a for a in [0]) if False else 0)
    # better: onset relative to release = speech onset - floor; speech onset = lead (first active) unless floor>lead (cluster)
    # use max(0, lead-floor) is probe convention; for idx12 floor>lead actual onset near release+30 unknown
    return rel, first_pkt, minm, worst, end, (rel+max(0,lead-floor))

if __name__=='__main__':
    name=sys.argv[1]; target=float(sys.argv[2]) if len(sys.argv)>2 else 90
    s=json.load(open(f'runs/{name}/summary.json'))
    for i in FIRST:
        e=s[i]
        rel,pkt,m,w,end,onset=sim(e,target)
        print(f"{i:2d} {e['text'][:12]:12s} floor{e['floor_ms']:3d} wc{e['wall_c4']:6.1f} pkt{pkt:5.0f} rel{rel:6.1f} minmargin{m:7.1f} worst{w} end{end:7.1f}")
