from __future__ import annotations

import os
import re
from typing import List


class Clause(str):
    """Clause text carrying TTS metadata (still a plain JSON-safe str)."""

    def __new__(cls, value: str, needs_continuation: bool = False) -> "Clause":
        obj = str.__new__(cls, value)
        obj.needs_continuation = bool(needs_continuation)
        return obj


class AdaptiveClauseSplitter:
    """Split streaming LLM tokens into speakable TTS clauses.

    - First clause flushes aggressively once >= first_min_chars and a punctuation
      boundary appears (or hard cap >= first_max_chars) to minimize TTFA.
    - Subsequent clauses wait for stronger sentence boundaries (>= next_min_chars)
      for smoother prosody and fewer TTS calls.
    """

    STRONG_PUNCT = set("。！？!?\n")
    SOFT_PUNCT = set("，,；;：:、")

    def __init__(
        self,
        first_min_chars: int = 2,
        first_max_chars: int = 6,
        next_min_chars: int = 18,
        next_max_chars: int = 48,
        punct_only: bool = False,
        hard_extra: int = 8,
        avoid_dangling: bool = True,
    ) -> None:
        self.first_min_chars = first_min_chars
        self.first_max_chars = first_max_chars
        self.next_min_chars = next_min_chars
        self.next_max_chars = next_max_chars
        # punct_only: past `max_chars`, keep looking for punctuation for up to
        # `hard_extra` more chars instead of cutting inside a word. Costs latency
        # (the clause grows) but never splits a word like "天气" -> "天|气".
        self.punct_only = punct_only
        self.hard_extra = hard_extra
        # Function words that read badly at the end of a spoken clause
        # ("...我需要" / "这个问题我"). When snapping a hard cut, prefer a token
        # boundary whose preceding char is NOT one of these.
        self.avoid_dangling = avoid_dangling
        self.DANGLING = set(
            "的了地得是我你他她它吗呢吧啊和与在就把被让给对从向以于之而且或但并还也都很更最"
        )
        # Character offsets of every LLM delta received so far, relative to the
        # start of the current buffer. A delta boundary is a token boundary, so
        # snapping a hard cut back to one of these avoids splitting a word
        # (e.g. cutting "实时天气" into "实时天|气") without running a tokenizer.
        self.boundaries: List[int] = []
        self.buf = ""
        self.first_emitted = False
        self._emitted_count = 0
        try:
            self._second_soft_min = int(os.getenv("CLAUSE_SECOND_SOFT_MIN_CHARS", "0"))
        except ValueError:
            self._second_soft_min = 0
        self._quote_first = os.getenv("CLAUSE_QUOTE_FIRST") == "1"
        self._list_labels = os.getenv("CLAUSE_LIST_LABELS") == "1"
        self._url_notice = os.getenv("TTS_URL_NOTICE") == "1"
        self._url_pending = ""
        self._in_url = False
        self._url_parens = 0
        self._pending_cut = 0
        # Optional: allow subsequent clauses to split at SOFT_PUNCT once the
        # clause reaches this many chars (0 = disabled, legacy behavior).
        try:
            self.next_soft_min_chars = int(
                os.environ.get("CLAUSE_NEXT_SOFT_MIN_CHARS", "0") or "0"
            )
        except ValueError:
            self.next_soft_min_chars = 0
        # Optional: enumeration commas (``、``) are list separators and can be
        # emitted earlier than sentence-internal commas so a long list clause
        # starts TTS before its final full stop arrives (0 = disabled).
        try:
            self.next_enum_min_chars = int(
                os.environ.get("CLAUSE_NEXT_ENUM_MIN_CHARS", "0") or "0"
            )
        except ValueError:
            self.next_enum_min_chars = 0

    @staticmethod
    def _read_operators(text: str) -> str:
        # Only inline numeric operators. An asterisk or '>' at the start of a
        # Markdown line still introduces a list/quote. Never cross a newline.
        if os.getenv("TTS_PROTECT_NUMBERS") != "1" or not (">" in text or "*" in text):
            return text
        words = {">": "大于", ">=": "大于等于", "*": "乘以"}
        return re.sub(r"(?<=\d)([%％]?)[ \t]*(>=?|\*)[ \t]*(?=[+\-−]?\d)",
                      lambda m: m[1] + words[m[2]], text)

    def _safe_cut(self, cut: int, minimum: int) -> int:
        # A delta may end just after the ':' of a time, the sign of a
        # temperature, or the first digit of a decimal. Wait for lookahead.
        # Keep operands together across streamed deltas, including a trailing
        # operator or horizontal space while the right operand is incomplete.
        if self._pending_cut:
            cut, self._pending_cut = self._pending_cut, 0
        token = r"[A-Za-z0-9０-９]+"
        join = r"(?:[.:：,/\-]|(?<=\d)[%％]?[ \t]*(?:>=?|\*)[ \t]*[+\-−]?(?=\d))"
        for match in re.finditer(rf"[+\-−￥¥$]?{token}(?:{join}{token})*[%％℃]?|[+\-−￥¥$]", self.buf):
            left, right = match.span()
            if right < len(self.buf) and self.buf[right] in '.:：,/-' and right+1 == len(self.buf):
                right += 1
            elif (left < cut and len(self.buf) - left <= 64
                  and (self.buf[right-1].isdigit() or self.buf[right-1] in "%％")
                  and right < len(self.buf)
                  and re.fullmatch(r"[ \t]*(?:(?:>=?|\*)[ \t]*[+\-−]?)?", self.buf[right:])):
                # Retry this exact cut when 5*8 vs closing emphasis 5** is clear.
                self._pending_cut = cut
                return -1
            if left < cut and (cut < right or cut == right == len(self.buf)):
                if left >= minimum:
                    return left
                if right-left > 64:
                    return cut
                return right if right < len(self.buf) else -1
        return cut

    # Match before punctuation and hard cuts can expose a protocol fragment.
    # Only ASCII HTTP(S) URIs. Adjacent Chinese prose ends a URI. Non-ASCII
    # paths/domains must be percent-encoded / punycoded for full coverage.
    _URL_START = re.compile(r"https?://(?=[a-z0-9_\[])", re.I | re.ASCII)
    _URL_CHARS = frozenset("-._~:/?#[]@!$&'*+,;=%")

    def feed(self, delta: str) -> List[str]:
        if not self._url_notice or not delta:
            return self._feed_text(delta)
        text = self._url_pending + delta
        self._url_pending = ""
        out: List[str] = []
        pos = 0
        while pos < len(text):
            if self._in_url:
                # Discard the URI body incrementally, even for very long queries.
                ch = text[pos]
                if ch == "(":
                    self._url_parens += 1
                elif ch == ")" and self._url_parens:
                    self._url_parens -= 1
                elif not (ch.isascii() and ch.isalnum() or ch in self._URL_CHARS):
                    self._in_url = False
                    if ch not in "，。？！、；：）】)>`":
                        continue  # Reconsider this character as ordinary text.
                pos += 1
                continue
            match = self._URL_START.search(text, pos)
            if not match:
                # Hold at most the length of 'https://' for the next delta.
                end = len(text)
                for start in range(max(pos, end - 8), end):
                    suffix = text[start:].lower()
                    if "https://".startswith(suffix) or "http://".startswith(suffix):
                        self._url_pending = text[start:]
                        end = start
                        break
                out.extend(self._feed_text(text[pos:end]))
                break
            out.extend(self._feed_text(text[pos:match.start()]))
            # Keep the notice intact even at first_max_chars < 6. Combine a
            # short unspoken lead-in with it to avoid a tiny standalone clause.
            lead = self.flush().rstrip("，,、:：;；（(<")
            pause = "，" if lead and lead[-1] not in self.STRONG_PUNCT else ""
            out.append(Clause(lead + pause + "链接请看屏幕。"))
            self.first_emitted = True
            self._emitted_count += 1
            self._in_url = True
            pos = match.end()
        return out

    # Chinese numbered list labels at the start of a line. Quantifiers are
    # bounded so lookahead never grows with the stream.
    _LIST_LABEL = re.compile(
        r"第[一二三四五六七八九十百千万零〇两0-9０-９]{1,4}"
        r"(?:部分|步骤|阶段|步|点|项|条|个|章|节)?[ \t]{0,4}[：:]"
    )

    def _list_label_state(self, start: int) -> int:
        # 1: label followed by content; 0: no label or no content;
        # -1: buffer ends inside the bounded lookahead.
        match = self._LIST_LABEL.match(self.buf, start)
        if not match:
            return 0
        rest = self.buf[match.end():match.end() + 8]
        skip = 0
        while skip < len(rest) and skip < 4 and rest[skip] in " \t":
            skip += 1
        if skip == len(rest):
            return -1
        ch = rest[skip]
        if ch in " \t\r" or ch in self.STRONG_PUNCT or ch in self.SOFT_PUNCT:
            return 0
        return 1

    def _list_label_colon(self, idx: int) -> bool:
        nl = self.buf.rfind("\n", 0, idx)
        if nl >= 0:
            start = nl + 1
        elif self.first_emitted:
            start = 0
        else:
            return False
        if not self._LIST_LABEL.fullmatch(self.buf, start, idx + 1):
            return False
        return self._list_label_state(start) != 0

    def _feed_text(self, delta: str) -> List[str]:
        if not delta:
            return []
        self.buf += delta
        # Offsets are relative to the remaining text after each split.
        self.boundaries.append(len(self.buf))
        out: List[str] = []

        while True:
            min_c = self.next_min_chars if self.first_emitted else self.first_min_chars
            max_c = self.next_max_chars if self.first_emitted else self.first_max_chars
            soft_min = self.next_soft_min_chars if self.first_emitted else 0
            enum_min = self.next_enum_min_chars if self.first_emitted else 0
            # Count emitted clauses, including notices, not delta or punctuation count.
            if self._emitted_count == 1 and self._second_soft_min > 0:
                soft_min = self._second_soft_min
            eff_min = min(min_c, soft_min) if soft_min > 0 else min_c
            if len(self.buf) < eff_min:
                break

            split_idx = -1
            label_cut = False
            for idx, ch in enumerate(self.buf):
                pos = idx + 1
                if (self._list_labels and ch == "\n" and idx > 0
                        and self._clean(self.buf[:idx])
                        and self._list_label_state(idx + 1) == 1):
                    split_idx = idx
                    label_cut = True
                    break
                # Only complete an emphatic second phrase. Keep short fragments
                # and ordinary sentence stops on the normal streaming policy.
                early_bang = (
                    self._emitted_count == 1 and ch in "！!" and pos < min_c
                    and os.getenv("CLAUSE_SECOND_BANG") == "1"
                    and re.fullmatch(r"[\u3400-\u9fff]{4,}", self.buf[:idx])
                )
                if early_bang or (ch in self.STRONG_PUNCT and pos >= eff_min):
                    split_idx = pos
                    break
                if ch in self.SOFT_PUNCT:
                    if (self._list_labels and ch in "：:"
                            and self._list_label_colon(idx)):
                        continue
                    if not self.first_emitted and pos >= min_c:
                        split_idx = pos
                        break
                    if (self.first_emitted and ch == "、" and enum_min > 0
                            and pos >= enum_min):
                        split_idx = pos
                        break
                    if self.first_emitted and soft_min > 0 and pos >= soft_min:
                        split_idx = pos
                        break
                    if pos >= max_c:
                        split_idx = pos
                        break

            if self._quote_first and not self.first_emitted:
                # At most six extra Han characters after an opening quote near
                # the first cut. Stop deferring as soon as the pattern fails.
                quoted = re.match(r'^[\u3400-\u9fff]{2,6}“', self.buf)
                if quoted and quoted.end() <= max_c + 1:
                    rest = self.buf[quoted.end():]
                    if re.fullmatch(r'[\u3400-\u9fff]{0,6}”?', rest):
                        break
                    end = re.match(r'[\u3400-\u9fff]{1,6}”[。，？！、；]', rest)
                    if end:
                        split_idx = quoted.end() + end.end()

            hard_c = max_c
            if split_idx == -1 and self.punct_only and len(self.buf) >= max_c:
                hard_c = max_c + self.hard_extra
                for idx in range(max_c, min(len(self.buf), hard_c)):
                    if self.buf[idx] in self.STRONG_PUNCT or self.buf[idx] in self.SOFT_PUNCT:
                        split_idx = idx + 1
                        break

            # Never hard-cut inside an unclosed opening quote: wait for the
            # closing quote or a sentence stop inside it (bounded so a runaway
            # quote cannot stall the first clause forever).  Example: a quoted
            # question cut before ``？`` used to produce "您刚才问的是“今天
            # 适合去公园" fragments; the bound keeps the whole quote intact.
            if split_idx == -1:
                qopen = self.buf.rfind("“")
                if qopen >= 0 and "”" not in self.buf[qopen + 1:]:
                    quote_cap = qopen + 1 + 16
                    if hard_c < quote_cap:
                        hard_c = quote_cap

            if split_idx == -1 and len(self.buf) >= hard_c:
                ws = -1
                for sep in (" ", "，", "。", "、", ",", "."):
                    ws = max(ws, self.buf.rfind(sep, min_c, hard_c))
                if ws != -1:
                    split_idx = ws + 1
                else:
                    # No punctuation: cut at the latest token boundary that still
                    # makes a clause of at least `min_c` chars, so we never slice
                    # through a word.
                    cands = [b for b in self.boundaries if min_c <= b <= hard_c]
                    if cands and self.avoid_dangling:
                        good = [b for b in cands
                                if self.buf[b - 1] not in self.DANGLING]
                        if good:
                            cands = good
                    split_idx = max(cands) if cands else hard_c

            if split_idx == -1:
                break

            if os.getenv("TTS_PROTECT_NUMBERS") == "1":
                if label_cut:
                    # A newline boundary cannot split a numeric token. Drop any
                    # earlier pending hard cut (it is inside this chunk).
                    self._pending_cut = 0
                else:
                    split_idx = self._safe_cut(split_idx, min_c)
                    if split_idx <= 0:
                        break
            raw_chunk = self.buf[:split_idx]
            chunk = self._clean(raw_chunk)
            self.buf = self.buf[split_idx:]
            self.boundaries = [b - split_idx for b in self.boundaries if b > split_idx]
            if chunk:
                tail = raw_chunk.rstrip()
                while tail and tail[-1] in "\u201d\u2019\u300d\u300f\uff09)\u3011]\u300b":
                    tail = tail[:-1]
                ends_punct = tail[-1:] in (self.STRONG_PUNCT | self.SOFT_PUNCT | {".", "\u2026"})
                out.append(Clause(chunk, needs_continuation=not ends_punct))
                self.first_emitted = True
                self._emitted_count += 1

        return out

    def flush(self) -> str:
        # Incomplete protocol prefixes without a host remain ordinary text.
        chunk = self._clean(self.buf + self._url_pending)
        self._url_pending = ""
        self._in_url = False
        self._url_parens = 0
        self.buf = ""
        self.boundaries.clear()
        self._pending_cut = 0
        return Clause(chunk, needs_continuation=False)

    @staticmethod
    def _clean(text: str) -> str:
        text = AdaptiveClauseSplitter._read_operators(text)
        text = re.sub(r"[*_`#>]+", "", text)
        text = text.strip()
        # An LLM delta can send final punctuation after a hard cut. Keep the
        # transcript intact, but do not synthesize or retry punctuation alone.
        if text and all(ch.isspace() or ch in "，,、；;：:。！？!?….”’」』）)】]》" for ch in text):
            return ""
        return text
