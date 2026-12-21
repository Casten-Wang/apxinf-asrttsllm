"""Offline evidence loader for the exact warm18B-turns archive. No sockets or synthesis."""
import ast
import json
import math
import os
from pathlib import Path
import re
import sys
from unittest.mock import patch
import wave

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from tts.continuity27 import audit as ev
from tts.continuity27.audit import need, sha
from playout import schedule

BASE = ROOT / 'runs/warm18B-turns'
SOURCE = ROOT / 'apps/B/gateway'
SPLITTER = '5b460fce2e3571cd37a8d6041092d5f310c362037c5729a709d906665591d072'
SESSION = '356c96891db7e6dc22dbf0c1b9014233b8f4858cbd96de4632e1da71d5a37a62'


def historical_rules():
    # Only pinned local source. Extract text-only methods, never import the gateway or runner.
    splitter = (SOURCE / 'clause_splitter.py').read_bytes()
    session = (SOURCE / 'session_orchestrator.py').read_bytes()
    need(sha(splitter) == SPLITTER and sha(session) == SESSION, 'rules_digest')
    scope = {'os': os, 're': re, 'List': list}
    exec(compile(splitter, '<pinned B splitter>', 'exec'), scope)
    cls, = [n for n in ast.parse(session).body if isinstance(n, ast.ClassDef) and n.name == 'VoiceSession']
    names = {'_make_clause_splitter', '_tts_sanitize_text', '_tts_clause_base', '_tts_punct_clean',
             '_tts_terminal_safe', '_tts_clause_text', '_tts_clause_candidates', '_tts_robust_clean_text',
             '_tts_robust_candidates'}
    cls.body = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in names]
    need(len(cls.body) == len(names), 'missing_rules')
    exec(compile(ast.Module(body=[cls], type_ignores=[]), '<pinned B text>', 'exec'), scope)
    return scope['VoiceSession']()


def verify_group(raw, gw):
    chunks = gw.split('"WebSocket /ws/voice" [accepted]')
    need(len(chunks) == 3 and gw.count('connection open') == 2, 'connections')
    for j, chunk in enumerate(chunks[1:], 1):
        batch = raw[14*(j-1):14*j]
        need([r['id'] for r in batch] == [f's{j}_t{i:02}' for i in range(1,15)], 'turn_ids')
        need(all(r['group'] == f's{j}' and r['metrics']['epoch'] == r['metrics']['seq'] == i
                 for i, r in enumerate(batch,1)), 'session_order')
        times = re.findall(r'^\[gw\] ttfa=([\d.]+).*? spec_adopt=1 ', chunk, re.M)
        need(len(times) == chunk.count('[gw] turn_end ') == 14 and all(
            abs(float(t) - r['metrics']['ttfa_ms']) <= .056 for t,r in zip(times,batch)), 'gw_sequence')
    need(len(raw) == 28, 'row_count')


def inspect(r, line, rules, cat):
    epoch = r['metrics']['epoch']
    tag = r['tag']
    need(tag == r['id']+'_'+r['id'] and r['sha256'] == cat[r['id']]['sha256']
         and r['group'] == cat[r['id']]['group'] and r['eos'] is False, 'input')
    need(not any(r[k] for k in ('barge','early','compromised','error','multi_epoch','clip'))
         and r['replies'] == 1, 'interrupted_or_abnormal')
    m = r['metrics']
    need(m['spec_attempted'] == m['spec_adopt'] == 1 and m['spec_discard'] == 0
         and m['spec_state'] == 'S3' and not m.get('history_uncommitted') and not m.get('history_status'), 'adoption')
    events = r['events']
    need(all(math.isfinite(t) and e['type'] in {'state','asr_final','metrics','llm_delta','tts_clause','llm_final'}
             and (e['epoch'] == epoch or (e['type']=='state' and e['state']=='listening' and e['epoch']==epoch-1))
             for t,e in events), 'event_epoch')
    (end,final),(_,idle) = events[-2:]
    need([e for t,e in events if e['type']=='llm_final'] == [final] and final['metrics']==m
         and final['text']==r['reply'] and end == r['final_ms'] and idle['type']=='state'
         and idle['state']=='idle', 'final')
    need([e['text'] for t,e in events if e['type']=='asr_final'] == r['asr'] and len(r['asr'])==1, 'asr')
    tokens = [e['delta'] for t,e in events if e['type']=='llm_delta']
    need(''.join(tokens) == r['reply'], 'reply_deltas')
    splitter = rules._make_clause_splitter()
    clauses = [c for d in tokens for c in splitter.feed(d)]
    rem = splitter.flush()
    if rem:
        clauses.append(rem)
    with wave.open(str(ev.path(BASE, tag+'.wav')), 'rb') as wav:
        need(wav.getparams()[:3] == (1,2,24000), 'wav_format')
        pcm = wav.readframes(wav.getnframes())
        need(len(pcm) == 2*wav.getnframes(), 'wav_length')
    parts = ev.split(r, pcm)
    need(clauses == [c['text'] for c in parts], 'clause_reconstruction')
    spans, _, queue_end = schedule(r['timeline'], 20)
    for c, clause in zip(parts,clauses):
        sizes = [] if c['first_packet'] is None else [p[2] for p in r['timeline'][c['first_packet']:c['last_packet']+1]]
        sizes_sum = sum(sizes)
        need(sizes_sum == (c['end_sample']-c['start_sample'])*2 and math.isfinite(c['tts_ms'])
             and c['tts_ms'] >= 0, 'accounting')
        candidates = rules._tts_robust_candidates(clause)
        need(1 <= c['attempts'] <= len(candidates), 'attempts')
        last = c['last_packet']
        after_final = None if last is None else round(spans[last][2] + sizes[-1]/48 - end, 2)
        c.update(queue_end_minus_final_ms=after_final, ref=f"{r['id']}/{c['order']}", line=line, continuation=clause.needs_continuation,
                 tts_text=candidates[c['attempts']-1], primary=candidates[0], packet_bytes=sizes,
                 pcm_bytes=sizes_sum, native=None)
    return dict(connection=r['group'], id=r['id'], epoch=epoch, line=line, adopted=True,
                delivered=True, cancelled=False, worker_generation=None, playback_ack=None,
                queue_end_minus_final_ms=round(queue_end-end,2), pcm_sha256=sha(pcm), clauses=parts)


def native_summary(turns, log):
    # Compare the complete text sequence of returned native records. Failed calls lack text.
    # Never pair every native attempt by ordinal, as there may be unlogged shadow calls.
    returned, broken = [], []
    for line, s in enumerate(log.splitlines(),1):
        if s.startswith('[q3tts] request failed:'):
            need('BrokenPipeError' in s, 'unknown_worker_error')
            broken.append(line)
        if s.startswith('[q3tts] text='):
            m = re.fullmatch(r'\[q3tts\] text=(.+) chunks=(\d+) first=([\d.]+)ms total=([\d.]+)ms complete=(True|False)', s)
            need(m is not None, 'worker_record')
            returned.append(dict(line=line, text=ast.literal_eval(m[1]), chunks=int(m[2]), first_ms=float(m[3]),
                                 total_ms=float(m[4]), complete=m[5]=='True'))
    parts = [c for turn in turns for c in turn['clauses']]
    targets = [c for c in parts if not c['tail_cut']]
    need([c['tts_text'] for c in targets] == [n['text'] for n in returned], 'native_text_order')
    for c,n in zip(targets, returned):
        c['native'] = n
    attempts = sum(c['attempts'] for c in parts)
    return dict(attempts=attempts, returned=len(returned), complete=sum(n['complete'] for n in returned),
                broken_pipe_lines=broken, excess_records=len(returned)+len(broken)-attempts)


def load():
    raw = ev.records(ev.path(BASE, 'voice.jsonl'))
    identity = ev.identity(BASE, raw, 'B')
    need(identity['paced'], 'client_type')
    digests = {k:sha(ev.path(BASE,k).read_bytes()) for k in ('voice.jsonl','starts.jsonl','gw.log','tts.log',
                                                             'sha.json','env.json','invocation.json')}
    env = ev.load_record((BASE/'env.json').read_bytes())
    need(env['TTS_ROBUST_STREAM']=='1' and env['TTS_STREAM_SR']=='24000'
         and env['SPEC_MAX_CLAUSES']=='1' and env['TTS_VOICEPACK']==env['APXINF_QWEN3TTS_VOICEPACK'], 'config')
    log = (BASE/'tts.log').read_text()
    need(log.count('[q3tts] ready in ') == 1 and log.count('voice pack: '+env['TTS_VOICEPACK']+' (')==1,'voicepack')
    verify_group(raw, (BASE/'gw.log').read_text())
    cat = {r['id']:r for r in json.loads((ROOT/'catalog.json').read_bytes())}
    rules = historical_rules()
    with patch.dict(os.environ,env,clear=True):
        turns = [inspect(r,i,rules,cat) for i,r in enumerate(raw,1)]
    for t in turns:
        t.update(settings=digests['env.json'], voice=env['TTS_VOICEPACK'], sample_rate=24000)
    return dict(archive=BASE.name, sha256=digests, turns=turns, native=native_summary(turns, log))
