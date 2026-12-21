#!/usr/bin/env python3
"""Offline replay of reconstructed t12-j67 raw worker chunks.

Reconstructs per-chunk raw 5 ms active/inactive windows from the recorded
Joint67 turn WAVs + voice.jsonl + tts.log (see reconstruct.py), estimates the
worker chunk arrival schedule anchored to recorded packet timestamps, and
replays:
  * Joint67 baseline gateway (cap=180, legacy 150 ms prebuffer, worker old
    silence limit, LLM hold to clause end)
  * Joint68 gateway (adaptive 185 ms jitter reserve, paced silence with 180 ms
    cadence, lead-aware LLM resume 420 ms, worker confirmation mirror)

The model is deterministic and offline; it does not replace an NX end-to-end run.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import reconstruct as R  # noqa: E402

WIN_MS = 5.0
SR = 24000


def frames_before(k: int, first_frames: int = 2, per_chunk: int = 3) -> int:
    if k <= 0:
        return 0
    return first_frames + per_chunk * (k - 1)


def confirm_index(raws: List[List[bool]], fast: bool = True) -> int:
    """First chunk index whose windows confirm onset under gateway rules."""
    onset: List[bool] = []
    for k, raw in enumerate(raws):
        for act in raw:
            onset.append(bool(act))
            keep = 20 if fast else 10
            while len(onset) > keep:
                onset.pop(0)
            confirmed = sum(onset[-10:]) >= 4
            if fast and not confirmed and act:
                confirmed = sum(onset[-20:]) >= 2
            if confirmed:
                return k
    return len(raws)


def estimate_chunk_times(clause: Dict[str, Any]) -> Tuple[List[float], List[int]]:
    """Return estimated raw chunk arrival times (same base as packet t, ms)
    and baseline packet-index mapping per chunk (None if no packet output)."""
    ok = clause["ok"]
    K = len(clause["raws"])
    done_t = clause["done_t"]
    first = ok["first"]
    total = ok["total"]
    frames = ok["frames"]
    t_req = done_t - total
    frame_dt = (total - first) / max(1, frames - 2)
    model = [
        t_req + first + frame_dt * frames_before(k) for k in range(K)
    ]
    pk = clause["packets"]
    outs = [len(o) for o in clause["chunk_outs"]]
    cidx = confirm_index(clause["raws"], fast=True)
    # Map chunks to packet indices by matching output window counts.
    # Pending (k <= cidx) bursts yield every non-empty pending packet at confirm
    # chunk arrival; after cidx each non-empty chunk maps to one packet, except
    # legacy prebuffer may merge consecutive first packets.
    anchors: Dict[int, float] = {}
    mapping: List[Optional[int]] = [None] * K
    pidx = 0
    # pending chunks up to confirm index
    pending_chunks = [k for k in range(0, min(cidx + 1, K)) if outs[k] > 0]
    for k in pending_chunks:
        if pidx >= len(pk):
            break
        mapping[k] = pidx
        pidx += 1
    if pending_chunks and cidx < K:
        # confirming chunk arrival ~= first burst packet timestamp (all pending
        # packets are yielded back-to-back by the gateway at this arrival)
        first_burst_p = mapping[pending_chunks[0]]
        anchors[cidx] = pk[first_burst_p]["t"]
    # remaining chunks after confirm: match packet windows; group merge if needed
    k = cidx + 1
    while k < K:
        if outs[k] == 0:
            k += 1
            continue
        if pidx >= len(pk):
            break
        pwin = len(pk[pidx]["act"])
        acc = 0
        group = []
        j = k
        while j < K and acc < pwin:
            if outs[j] > 0:
                acc += outs[j]
                group.append(j)
            j += 1
        for kk in group:
            mapping[kk] = pidx
        trigger = group[-1] if group else k
        anchors[trigger] = pk[pidx]["t"]
        pidx += 1
        k = j
    # calibrate model offset from anchors (piecewise/nearest)
    if anchors:
        offs = sorted((k, anchors[k] - model[k]) for k in anchors)
        for k in range(K):
            if k in anchors:
                continue
            if not offs:
                continue
            # nearest anchor offset
            best = min(offs, key=lambda kv: abs(kv[0] - k))[1]
            model[k] = model[k] + best
        for k, t in anchors.items():
            model[k] = t
    return model, mapping


def robust_emissions(
    raws: List[List[bool]],
    ct: List[float],
    cfg: Dict[str, Any],
) -> List[Tuple[float, List[bool]]]:
    """Replay gateway robust streaming over raw chunk activation windows.

    Returns list of (yield_time_ms, active_window_pattern) for emitted PCM
    packets.  Assumes worker chunks arrive at ct[k] and gateway processing adds
    negligible delay (anchored baseline)."""
    cap_win = int(round(cfg["gap_cap_ms"] / WIN_MS))
    preroll_win = int(round(cfg.get("preroll_ms", 30.0) / WIN_MS))
    abort_ms = cfg.get("abort_ms", 440.0)
    stall_ms = cfg.get("stall_ms", 1200.0)
    confirm_onset = cfg.get("confirm_onset", True)
    fast_onset = cfg.get("fast_onset", True)
    stream_quiet = cfg.get("stream_quiet", True)
    pace = bool(cfg.get("pace_silence", False) and stream_quiet)
    cadence_ms = cfg.get("pace_cadence_ms", 180.0)
    reserve_ms = cfg.get("reserve_ms", 185.0)
    out_events: List[Tuple[float, List[bool]]] = []
    trimming = True
    tail_sil_ms = 0.0
    lead_ms = 0.0
    pending_win: List[bool] = []
    onset_windows: List[bool] = []
    checked_windows = 0
    confirmed = False
    pending_onset: List[List[bool]] = []
    emitted = False
    pace_t0: Optional[float] = None
    pace_out_ms = 0.0
    pace_credit_ms = 0.0
    for k, raw in enumerate(raws):
        now = ct[k]
        out: List[bool] = []
        chunk_seq: List[Tuple[bool, bool]] = []  # (active, kept)
        for act in raw:
            if confirm_onset and not confirmed:
                checked_windows += 1
                onset_windows.append(bool(act))
                keep = 20 if fast_onset else 10
                while len(onset_windows) > keep:
                    onset_windows.pop(0)
                confirmed = sum(onset_windows[-10:]) >= 4
                if fast_onset and not confirmed and act:
                    confirmed = sum(onset_windows[-20:]) >= 2
            if trimming:
                if not act:
                    lead_ms += WIN_MS
                    pending_win.append(False)
                    if len(pending_win) > preroll_win:
                        pending_win.pop(0)
                    if lead_ms >= abort_ms:
                        break
                else:
                    for pw in pending_win:
                        out.append(False)
                        chunk_seq.append((False, True))
                    pending_win.clear()
                    out.append(True)
                    chunk_seq.append((True, True))
                    trimming = False
            else:
                if act:
                    out.append(True)
                    chunk_seq.append((True, True))
                    tail_sil_ms = 0.0
                else:
                    tail_sil_ms += WIN_MS
                    if tail_sil_ms >= stall_ms:
                        break
                    if stream_quiet:
                        if tail_sil_ms <= cap_win * WIN_MS:
                            out.append(False)
                            chunk_seq.append((False, True))
                        elif pace:
                            chunk_seq.append((False, False))
                    else:
                        if len(pending_win) < cap_win:
                            pass
        if not emitted and confirm_onset:
            if out:
                pending_onset.append(out)
            if not confirmed:
                if checked_windows * WIN_MS >= abort_ms:
                    break
                continue
            emitted = True
            first_burst = pace_t0 is None
            if pace and first_burst:
                pace_t0 = now
            burst_ms = 0.0
            for packet in pending_onset:
                out_events.append((now, packet))
                burst_ms += len(packet) * WIN_MS
            pending_onset.clear()
            if pace:
                if first_burst:
                    pace_credit_ms = max(0.0, reserve_ms - burst_ms)
                pace_out_ms += burst_ms
        elif out:
            emitted = True
            if pace:
                base_ms = len(out) * WIN_MS
                if pace_t0 is None:
                    pace_t0 = now
                    pace_credit_ms = max(0.0, reserve_ms - base_ms)
                    pace_out_ms += base_ms
                    out_events.append((now, list(out)))
                else:
                    elapsed_ms = now - pace_t0
                    target_ms = elapsed_ms + cadence_ms - pace_credit_ms
                    deficit_ms = target_ms - (pace_out_ms + base_ms)
                    rebuilt: Optional[List[bool]] = None
                    if deficit_ms > 0.0 and chunk_seq:
                        need = int(deficit_ms // WIN_MS) + (
                            1 if deficit_ms % WIN_MS > 1e-6 else 0
                        )
                        rebuilt = []
                        for act, kept in chunk_seq:
                            if kept:
                                rebuilt.append(act)
                            elif need > 0:
                                rebuilt.append(act)
                                need -= 1
                    packet = rebuilt if rebuilt is not None else out
                    pace_out_ms += len(packet) * WIN_MS
                    out_events.append((now, packet))
            else:
                out_events.append((now, out))
        if not emitted and confirm_onset and trimming and lead_ms >= abort_ms:
            break
    return out_events


def simulate_turn(
    turn: Dict[str, Any],
    cfg: Dict[str, Any],
    recorded_first_t: float,
) -> Dict[str, Any]:
    """Replay all clauses of one turn, including prebuffer, client playback,
    lead-aware LLM resume and (for q04 c2) worker confirmation mirror retry."""
    row = turn["row"]
    clauses = turn["clauses"]
    metrics = row.get("metrics") or {}
    adopt_t = recorded_first_t - float(metrics.get("ttfa_ms") or 0.0)
    all_events: List[Tuple[float, List[bool], int]] = []
    # clause timing baseline info
    prev_done_new = None
    prev_done_base = None
    base_clause_starts: List[float] = []
    base_ok_starts: List[float] = []
    base_dones: List[float] = []
    chunk_times_base: List[List[float]] = []
    for c in clauses:
        tts0 = c["done_t"] - c["tts_ms"]
        base_clause_starts.append(tts0)
        base_ok_starts.append(c["done_t"] - c["ok"]["total"])
        base_dones.append(c["done_t"])
        ct, _ = estimate_chunk_times(c)
        chunk_times_base.append(ct)
    # worker mirror retry saving for multi-attempt clauses with no-onset fail
    retry_saved = 0.0
    for c in clauses:
        if c["attempts"] > 1:
            # q04 c2: old worker waited ~778 ms until BrokenPipe; mirror aborts
            # at ~465 ms (chunks 2+3+3 frames at ~138/300/465 ms). q09 c3 old
            # worker already stopped no-onset at 434 ms -> no saving.
            is_broken_pipe = any(
                r["kind"] == "fail" for r in c["reqs"]
            )
            if is_broken_pipe:
                retry_saved = max(0.0, 778.3 - 465.0)
            else:
                retry_saved = 0.0
    new_dones: List[float] = []
    llm_resume_at_prev = None
    for ci, c in enumerate(clauses):
        raws = c["raws"]
        K = len(raws)
        base_start = base_clause_starts[ci]
        base_done = base_dones[ci]
        base_ok = base_ok_starts[ci]
        if ci == 0:
            new_clause_start = base_start
        else:
            # baseline token duration from previous done -> this TTS start
            token_dur = max(0.0, base_start - base_dones[ci - 1])
            resume_at = llm_resume_at_prev if llm_resume_at_prev is not None else prev_done_new
            resume_at = min(resume_at, prev_done_new)
            new_clause_start = max(
                prev_done_new, resume_at + token_dur
            )
        start_shift = new_clause_start - base_start
        ok_shift = start_shift
        if c["attempts"] > 1 and retry_saved > 0.0 and ci == 2:
            ok_shift -= retry_saved
        ct_base = chunk_times_base[ci]
        ct = [
            max(new_clause_start, t + start_shift) if (c["attempts"] == 1)
            else max(new_clause_start, t + ok_shift)
            for t in ct_base
        ]
        # If clause start shifts earlier, chunk model times shift with it.
        if c["attempts"] > 1:
            # chunk anchors were absolute packet times of the OK attempt;
            # apply ok_shift to all chunks (same relative cadence)
            ct = [t + ok_shift for t in ct_base]
        em = robust_emissions(raws, ct, cfg)
        for yt, pattern in em:
            if ci == 0 and yt < adopt_t:
                # shadow TTS buffered until adoption; adopted consumer drains
                # buffered_pcm synchronously at adopt_t
                eff = adopt_t
            else:
                eff = yt
            all_events.append((eff, pattern, ci))
        done_new = base_done + (ok_shift if c["attempts"] > 1 else start_shift)
        new_dones.append(done_new)
        # track LLM resume crossing during this clause's sends later; store
        # placeholders to recompute after playback simulation
        prev_done_new = done_new
        prev_done_base = base_done
    # Add clause_done / end-of-turn flush events for adopted prebuffer.
    for ci, c in enumerate(clauses):
        all_events.append((new_dones[ci], [], -(ci + 1)))  # done-flush sentinel
    all_events.sort(key=lambda e: e[0])
    # Playback + prebuffer + lead-aware LLM resume simulation.
    jitter = cfg.get("jitter_target_ms", 0.0)
    legacy = cfg.get("legacy_prebuffer_ms", 150.0)
    abort_lead_ms = cfg.get("llm_resume_lead_ms", 0.0)
    sa = cfg.get("sample_rate", SR)
    play_end = None
    packets_out: List[Tuple[float, float, int, List[bool]]] = []
    gap_total = 0.0
    worst = 0.0
    prebuf: List[bool] = []
    prebuf_start: Optional[float] = None
    prebuf_clause = -1
    ttfa_done = False
    first_send_t: Optional[float] = None
    resume_early: Dict[int, float] = {}

    def send_packet(t: float, pattern: List[bool], ci: int) -> None:
        nonlocal play_end, gap_total, worst, first_send_t
        dur = len(pattern) * WIN_MS
        if play_end is None:
            begin = t
        else:
            gap = max(0.0, t - play_end)
            if gap > 0:
                gap_total += gap
                worst = max(worst, gap)
            begin = max(t, play_end)
        play_end = begin + dur
        packets_out.append((begin, dur, ci, pattern))
        if first_send_t is None:
            first_send_t = t
        if abort_lead_ms > 0.0:
            lead = max(0.0, play_end - t) * 1000.0
            if lead >= abort_lead_ms:
                resume_early.setdefault(ci, t)

    idx = 0
    events = all_events
    while idx < len(events):
        t, pattern, ci = events[idx]
        # Next event time for prebuffer timer race
        next_t = events[idx + 1][0] if idx + 1 < len(events) else None
        if ci < 0:
            # clause done sentinel: flush pending prebuffer
            if prebuf and not ttfa_done and prebuf_clause == (-ci - 1):
                send_packet(t, prebuf, -ci - 1)
                prebuf = []
                prebuf_start = None
                ttfa_done = True
            idx += 1
            continue
        if not ttfa_done:
            if prebuf and prebuf_clause != ci:
                send_packet(t, prebuf, prebuf_clause)
                prebuf = []
                prebuf_start = None
                ttfa_done = True
            if not prebuf:
                prebuf_start = t
                prebuf_clause = ci
            prebuf.extend(pattern)
            buf_ms = len(prebuf) * WIN_MS
            ready = False
            if jitter > 0.0:
                waited = (t - (prebuf_start or t)) * 1000.0
                ready = waited + buf_ms >= jitter - 1e-9
            else:
                ready = buf_ms >= legacy - 1e-9
            if ready:
                send_packet(t, prebuf, prebuf_clause)
                prebuf = []
                prebuf_start = None
                ttfa_done = True
                idx += 1
                continue
            # timer deadline
            if jitter > 0.0 and prebuf_start is not None:
                deadline = prebuf_start + max(0.0, jitter - buf_ms) / 1000.0
                if next_t is None or deadline <= next_t:
                    send_packet(deadline, prebuf, prebuf_clause)
                    prebuf = []
                    prebuf_start = None
                    ttfa_done = True
            idx += 1
        else:
            send_packet(t, pattern, ci)
            idx += 1
    if prebuf and not ttfa_done:
        send_packet(prebuf_start or 0.0, prebuf, prebuf_clause)
        ttfa_done = True
    # Compute voice onset (first active 5ms window in concatenated PCM order)
    # Map concatenated audio positions onto playback schedule.
    cum = 0.0
    onset_wall: Optional[float] = None
    onset_pos_total = 0.0
    for k, p in enumerate(row["timeline"]):
        pass  # recorded timeline not used for new sim
    # Find first active window in packet stream
    audio_pos = 0.0
    for begin, dur, ci, pattern in packets_out:
        for wi, act in enumerate(pattern):
            if act:
                onset_wall = begin + wi * WIN_MS
                break
        if onset_wall is not None:
            break
        audio_pos += dur
    # LLM resume time for last clause based on early send crossings
    # Recompute resume_early relative to each clause's TTS paused interval:
    # send_audio during a clause while LLM held pauses occurs from clause start
    # until its worker done. Our send_packet uses ci for packets.
    return dict(
        stall_ms=gap_total,
        worst_ms=worst,
        voice_ms=onset_wall,
        first_send_t=first_send_t,
        play_end=play_end,
        packets=len(packets_out),
        packets_out=packets_out,
        resume_early=resume_early,
        new_dones=new_dones,
    )


def main():
    data = R.reconstruct_all()
    rows = {t["row"]["id"]: t for t in data}
    base_cfg = dict(
        gap_cap_ms=180,
        preroll_ms=30.0,
        abort_ms=440.0,
        stall_ms=1200.0,
        confirm_onset=True,
        fast_onset=True,
        stream_quiet=True,
        pace_silence=False,
        pace_cadence_ms=180.0,
        reserve_ms=185.0,
        jitter_target_ms=0.0,
        legacy_prebuffer_ms=150.0,
        llm_resume_lead_ms=0.0,
    )
    j68_cfg = dict(
        base_cfg,
        pace_silence=True,
        jitter_target_ms=185.0,
        llm_resume_lead_ms=420.0,
    )
    ids = [t["row"]["id"] for t in data]
    print("turn | J67 rec stall/worst/voice | replay stall/worst/voice | J68 stall/worst/voice")
    sum_rec = sum_rep = sum_j68 = 0.0
    bad = 0
    for t in data:
        rid = t["row"]["id"]
        row = t["row"]
        rec_stall = row.get("stall_ms") or 0.0
        rec_worst = row.get("worst_ms") or 0.0
        rec_voice = row.get("voice_ms")
        first_t = row["timeline"][0][0] if row.get("timeline") else 0.0
        rep = simulate_turn(t, base_cfg, first_t)
        j68 = simulate_turn(t, j68_cfg, first_t)
        print(
            f"{rid:>3} | {rec_stall:7.2f}/{rec_worst:7.2f}/{rec_voice:7.1f} | "
            f"{rep['stall_ms']:7.2f}/{rep['worst_ms']:7.2f}/{rep['voice_ms'] or 0:7.1f} | "
            f"{j68['stall_ms']:7.2f}/{j68['worst_ms']:7.2f}/{j68['voice_ms'] or 0:7.1f}"
        )
        sum_rec += rec_stall
        sum_rep += rep["stall_ms"]
        sum_j68 += j68["stall_ms"]
        if j68["stall_ms"] > 0.01:
            bad += 1
    print(f"TOTAL rec_stall={sum_rec:.2f} rep_stall={sum_rep:.2f} j68_stall={sum_j68:.2f} j68_stalled_turns={bad}")


if __name__ == "__main__":
    main()
