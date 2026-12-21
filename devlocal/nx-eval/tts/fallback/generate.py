"""Generate W application and incremental native patches without editing either tree.

native.patch is applied AFTER tts/fixed_prompt.patch and tts/extra/onset.patch
in the same -p1 staging directory used by tts/build_onset.sh. Apply app.patch
with -p1 to an independent copy of apps/W. No Cargo, device or model needed.
"""
import difflib
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
W = ROOT / 'apps/W'
NATIVE = ROOT.parents[1] / 'scratch/tts_single/nx_src'
GW = 'gateway/session_orchestrator.py'
WORKER = 'workers/qwen3_tts_server.py'
MODEL = 'crates/apxinf-model/src/qwen3_tts/model.rs'
RUNNER = 'crates/apxinf-model/src/cuda_qwen3_tts/model_runner/mod.rs'
TRAIT = 'crates/apxinf-model/src/tts_trait.rs'
BINDING = 'crates/apxinf-py/src/lib.rs'
FRONTEND = 'crates/apxinf-model/src/cuda_qwen3_tts/frontend.rs'
APP_HASH = {GW: 'fdc59423722826d783f5d271e36bfbf074fa596c1834f3aee9e298645d0ecce6',
            WORKER: '4909eb5ed2345925f2ba99fe1a8411c61c59e0df5d9b7637db3def16d220851c'}


def once(src, old, new):
    if src.count(old) != 1:
        raise ValueError(f'expected one match: {old!r}, got {src.count(old)}')
    return src.replace(old, new)


def gateway(src):
    # When adoption succeeds, _run_full_turn has advanced epoch by one. Do not
    # grant a fallback while waiting for ASR after epoch changed, before adoption.
    src = once(src, '        spec.state = SPEC_S3_ADOPTED\n', '''        spec.state = SPEC_S3_ADOPTED
        spec.onset_epoch = epoch
''')
    src = once(src, '                    spec_clause_meta: Dict[str, Any] = {}\n', '''                    spec_clause_meta: Dict[str, Any] = {}
                    if (spec_robust_mode and clause_idx == 0 and self.tts_stream_addr
                            and os.getenv("TTS_ONSET_FALLBACK_V1") == "1"):
                        spec_clause_meta["_onset_current"] = lambda: (
                            self._spec_alive(spec) and not spec.overflow and spec.first_pcm_ts is None
                            and self.epoch == getattr(spec, "onset_epoch", spec.epoch))
''')
    src = once(src, '                clause_meta: Dict[str, Any] = {}\n', '''                clause_meta: Dict[str, Any] = {}
                if (robust_mode and clause_idx == 0 and self.tts_stream_addr
                        and os.getenv("TTS_ONSET_FALLBACK_V1") == "1"):
                    clause_meta["_onset_current"] = lambda: (
                        not stop_consumer and self.epoch == epoch and metrics["ttfa_ms"] is None)
''')
    for before, dest, meta in [('                        if spec_clause_extra["tail_cut"]', 'spec_clause_extra', 'spec_clause_meta'),
                               ('                    clause_payload["tail_cut"] =', 'clause_payload', 'clause_meta')]:
        indent = before[:len(before)-len(before.lstrip())]
        src = once(src, before, f'{indent}if {meta}.get("onset_retry_v1"):\n{indent}    {dest}["onset_retry_v1"] = True\n' + before)
    start, end = src.index('    async def _tts_stream_clause_robust('), src.index('    async def _tts_stream_clause(')
    body = src[start:end].replace('await asyncio.wait_for(', 'await wait_io(')
    body = once(body, '        meta["failed"] = True\n        meta["tail_cut"] = False', '''        current = meta.pop("_onset_current", None)
        fallback = (completion and clause_idx == 0 and callable(current)
                    and os.getenv("TTS_ONSET_FALLBACK_V1") == "1"
                    and os.getenv("TTS_STOP_SILENCE") == "1"
                    and sr == 24000 and threshold == 0.010 and abort_ms == 900.0)
        wait_io = asyncio.wait_for
        if fallback:
            # On Python 3.9 wait_for may swallow cancellation if a socket
            # operation completes at the same time. Q1NS can be coalesced
            # with ANY triggering receive, not just the final marker read.
            async def guarded_io(operation, timeout):
                reader = asyncio.ensure_future(operation)
                try:
                    done, _ = await asyncio.wait({reader}, timeout=timeout)
                    if not done:
                        raise asyncio.TimeoutError()
                    return reader.result()
                finally:
                    if not reader.done():
                        reader.cancel()
                        await asyncio.gather(reader, return_exceptions=True)
                    elif not reader.cancelled():
                        reader.exception()
            wait_io = guarded_io
        native_attempt = 0
        meta.pop("onset_retry_v1", None)
        meta["failed"] = True
        meta["tail_cut"] = False''')
    body = once(body, '                meta["attempts"] = attempt + 1', '''                meta["attempts"] = attempt + 1 + native_attempt
                offer = fallback and attempt == 0 and current()''')
    body = once(body, '                    request = {"text": tts_text}', '''                    request = {"text": tts_text}
                    if offer and current():
                        request["onset_offer_v1"] = True
                    else:
                        offer = False''')
    # Neither side sends any active PCM from attempt zero before the ACK. A
    # marker cannot be mistaken for a legal PCM length. A legacy zero cancels.
    body = once(body, '''                        if trimming and lead_ms >= abort_ms:
                            break''', '''                        if trimming and lead_ms >= abort_ms:
                            if (not offer or emitted or native_attempt or rem or not current()
                                    or np.any(rms > threshold)):
                                break

                            async def read_offer():
                                while len(buf) < 4:
                                    extra = await loop.sock_recv(sock, 4 - len(buf))
                                    if not extra:
                                        break
                                    buf.extend(extra)
                                return buf == b"Q1NS"

                            if not await wait_io(read_offer(), timeout=0.30):
                                break
                            # A discard/reset may have raced the marker. Check after
                            # the last await, then write one byte nonblocking in this
                            # event-loop turn. No acknowledgement on cancellation.
                            task = asyncio.current_task()
                            if not current() or getattr(task, "cancelling", lambda: 0)():
                                return
                            if sock.send(b"R") != 1:
                                break
                            native_attempt = 1
                            meta["onset_retry_v1"] = True
                            meta["attempts"] += 1
                            offer = False
                            pending_win.clear()
                            buf.clear()
                            lead_ms = 0.0
                            if self._trace:
                                self._trc("tts_onset_retry", idx=clause_idx, attempt=1)
                            continue''')
    body = once(body, '                if attempt < len(candidates) - 1:', '''                if fallback and not current():
                    return
                if attempt < len(candidates) - 1:''')
    body = body.replace('attempt=attempt,', 'attempt=attempt + native_attempt,')
    body = body.replace('attempt + 1,\n', 'attempt + 1 + native_attempt,\n').replace('len(candidates),\n', 'len(candidates) + native_attempt,\n')
    body = body.replace('% (clause_idx, len(candidates), tts_text', '% (clause_idx, len(candidates) + native_attempt, tts_text')
    return src[:start] + body + src[end:]


def worker(src):
    src = once(src, 'Frames are written from the synthesis thread itself', '''If both peers opt in to onset_offer_v1, after the triggering quiet packet
only, the worker may send Q1NS instead of a length. A one-byte R permits a
single native retry on THIS connection, with the same text. No other client
can redeem it. The ordinary completion trailer terminates the final stream.

Frames are written from the synthesis thread itself''')
    src = once(src, '        self.voiced = False', '''        self.voiced = False
        self.offer = self.confirmed_quiet = False''')
    src = once(src, '        for level in np.sqrt(np.mean(arr * arr, axis=1)):', '''        levels = np.sqrt(np.mean(arr * arr, axis=1))
        for level in levels:''')
    src = once(src, '                    raise GatewayCut("stall" if self.voiced else "no-onset")', '''                    # The cutoff can occur mid-packet. A later active window
                    # in this packet or an unevaluated remainder vetoes retry.
                    self.confirmed_quiet = (self.offer and not self.voiced and not self.rem.size
                                            and bool(np.all(levels <= self.threshold)))
                    raise GatewayCut("stall" if self.voiced else "no-onset")''')
    src = once(src, '    return request["text"].strip(), limit, completion', '''    if (completion and limit is not None and limit.threshold == 0.010 and limit.abort_ms == 900
            and request.get("onset_offer_v1") is True and os.getenv("TTS_ONSET_FALLBACK_V1") == "1"
            and os.getenv("APXINF_TTS_ZH_ONSET") != "1"):
        limit.offer = True
    return request["text"].strip(), limit, completion''')
    src = once(src, '        status = synthesize(runner, conn, writer, text, limit)', '''        status = synthesize(runner, conn, writer, text, limit)
        if (status == b"Q1ST" and limit is not None and limit.confirmed_quiet
                and getattr(runner, "supports_onset_retry_v1", False) is True):
            conn.sendall(b"Q1NS")
            saved_timeout = conn.gettimeout()
            try:
                conn.settimeout(0.5)
                if conn.recv(1) != b"R":
                    return b"Q1ST"
            finally:
                conn.settimeout(saved_timeout)
            fresh = SilenceLimit(limit.threshold, limit.abort_ms, limit.stall_ms)
            print("[q3tts] onset_retry_v1 same_text=1", flush=True)
            status = synthesize(runner, conn, writer, text, fresh, onset_retry_v1=True)''')
    src = once(src, 'def synthesize(runner, conn, writer, text, limit) -> bytes:',
               'def synthesize(runner, conn, writer, text, limit, *, onset_retry_v1=False) -> bytes:')
    src = once(src, '        audio = runner.speak_stream(text, sink, max_seconds=budget)', '''        if onset_retry_v1:
            audio = runner.speak_stream(text, sink, max_seconds=budget, onset_retry_v1=True)
        else:
            audio = runner.speak_stream(text, sink, max_seconds=budget)''')
    src = once(src, 'def main() -> None:\n', '''def main() -> None:
    if os.getenv("TTS_ONSET_FALLBACK_V1") == "1" and os.getenv("APXINF_TTS_ZH_ONSET") == "1":
        raise ValueError("request fallback conflicts with global onset ablation")
''')
    return src


def native(files):
    files[TRAIT] = once(files[TRAIT], "pub struct TtsSampling<'a> {", """pub struct TtsSampling<'a> {
    /// Qwen3 fixed Mandarin voice, a single stream retry after verified silence.
    pub onset_retry_v1: bool,""")
    files[BINDING] = once(files[BINDING], '    /// Native Qwen3-TTS, streaming:', '''    #[getter]
    fn supports_onset_retry_v1(&self) -> bool {
        true
    }

    /// Native Qwen3-TTS, streaming:''')
    files[BINDING] = once(files[BINDING], '(text, sink, voice=None, language=None, max_seconds=None)',
                           '(text, sink, voice=None, language=None, max_seconds=None, *, onset_retry_v1=false)')
    left, right = files[BINDING].split("    fn speak_stream<'py>(")
    right = right.replace('        max_seconds: Option<f32>,', '        max_seconds: Option<f32>,\n        onset_retry_v1: bool,', 1)
    right = right.replace('                max_seconds,', '                max_seconds,\n                onset_retry_v1,', 1)
    files[BINDING] = left + "    fn speak_stream<'py>(" + right
    files[RUNNER] = once(files[RUNNER], '        let (mut code, mut hidden) = self.model.prefill_host_hidden(&values, prompt_rows)?;', '''        let (mut code, mut hidden) = self.model.prefill_host_hidden_with_onset(
            &values,
            prompt_rows,
            !collect && request.sampling.onset_retry_v1,
        )?;''')
    files[MODEL] = once(files[MODEL], '        let mut code = self.prefill_host(values, tokens, None)?;', '''        self.prefill_host_hidden_with_onset(values, tokens, false)
    }

    pub(crate) fn prefill_host_hidden_with_onset(
        &self,
        values: &[bf16],
        tokens: usize,
        onset_retry_v1: bool,
    ) -> Result<(i32, Vec<bf16>)> {
        let mut code = self.prefill_host(values, tokens, None)?;''')
    files[MODEL] = once(files[MODEL], '        if code == 468 && std::env::var("APXINF_TTS_ZH_ONSET").as_deref() == Ok("1") {', '''        if code == 468
            && (onset_retry_v1 || std::env::var("APXINF_TTS_ZH_ONSET").as_deref() == Ok("1"))
        {''')
    files[MODEL] = once(files[MODEL], '            let scores = host_logits.as_bf16()?;', '''            let scores = host_logits.as_bf16()?;
            if scores.len() < 2048 || !scores[468].to_f32().is_finite() {
                return Err(Error::Other("bad prefill logits for onset retry".into()));
            }''')
    return files


def apply(directory, patch):
    subprocess.run(['patch', '-p1', '--batch', '--fuzz=0', '-d', str(directory)], input=patch.encode(),
                   stdout=subprocess.PIPE, check=True)


def stage(directory):
    for path in APP_HASH:
        data = (W / path).read_bytes()
        if hashlib.sha256(data).hexdigest() != APP_HASH[path]:
            raise ValueError('W changed: ' + path)
        (directory/path).parent.mkdir(parents=True, exist_ok=True)
        (directory/path).write_bytes(data)
    root = directory / 'apxinf-unified'
    for path in (MODEL, TRAIT, RUNNER, BINDING, FRONTEND):
        (root/path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(NATIVE/path, root/path)
    for name in ('fixed_prompt.patch', 'extra/onset.patch'):
        apply(directory, (HERE.parent / name).read_text())
    return root


def diff(path, before, after):
    return ''.join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                        fromfile='a/' + path, tofile='b/' + path))


def generate():
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        directory = Path(tmp)
        root = stage(directory)
        old = {p: (root / p).read_text() for p in (TRAIT, BINDING, RUNNER, MODEL)}
        new = native(old.copy())
        app = {p: (directory / p).read_text() for p in (GW, WORKER)}
        result = {GW: gateway(app[GW]), WORKER: worker(app[WORKER])}
        patches = {'app.patch': ''.join(diff(p, app[p], result[p]) for p in app),
                   'native.patch': ''.join(diff('apxinf-unified/' + p, old[p], new[p]) for p in old)}
        for data in patches.values():
            apply(directory, data)
        for path, text in result.items():
            compile(text, path, 'exec')
            if (directory/path).read_text() != text:
                raise AssertionError(path)
        for path, text in new.items():
            if (root / path).read_text() != text:
                raise AssertionError(path)
        return patches


if __name__ == '__main__':
    for name, data in generate().items():
        (HERE / name).write_text(data)
        print(name, hashlib.sha256(data.encode()).hexdigest())
