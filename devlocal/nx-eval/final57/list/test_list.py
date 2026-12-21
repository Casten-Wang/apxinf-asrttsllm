"""Offline tests for the narrow Chinese numbered-list clause preservation."""
from __future__ import annotations

import importlib.util
import json
import os
import random
import re
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "apps/Joint54/gateway/clause_splitter.py"
TRIAL = ROOT / "apps/List57/gateway/clause_splitter.py"
ENV = {
    "CLAUSE_SECOND_SOFT_MIN_CHARS": "6",
    "CLAUSE_NEXT_SOFT_MIN_CHARS": "9",
    "CLAUSE_QUOTE_FIRST": "1",
    "TTS_URL_NOTICE": "1",
    "TTS_PROTECT_NUMBERS": "1",
}


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.AdaptiveClauseSplitter


Base = load(BASE, "base_splitter")
Trial = load(TRIAL, "trial_splitter")


def stream(arm, deltas, on=True, args=(3, 6, 8, 48)):
    env = dict(ENV, CLAUSE_LIST_LABELS=str(int(on)))
    with patch.dict(os.environ, env, clear=False):
        s = arm(*args)
        out = []
        for i, d in enumerate(deltas, 1):
            out.extend((i, str(c), c.needs_continuation) for c in s.feed(d))
        c = s.flush()
        if c:
            out.append((len(deltas), str(c), c.needs_continuation))
        assert not s.flush()
        return out


def texts(result):
    return [x[1] for x in result]


def feed(splitter, deltas):
    out = []
    for d in deltas:
        out.extend(splitter.feed(d))
    tail = splitter.flush()
    if tail:
        out.append(tail)
    return [str(c) for c in out]


def random_deltas(text, rng, keep=0.45):
    cuts = [0] + [n for n in range(1, len(text)) if rng.random() < keep] + [len(text)]
    return [text[a:b] for a, b in zip(cuts, cuts[1:])]


S2_T01 = "第一步：明确本周学习目标。\n第二步：按计划执行并记录进度。\n第三步：复习所学内容以巩固记忆。"
S2_T02 = "第一步：收集资料。\n第二步：整理笔记。\n第三步：复习所学内容以巩固记忆。"
S2_T06 = "第一步：收集资料。\n第二步：练习口语。\n第三步：复习所学内容以巩固记忆。"


def test_observed_cases():
    assert texts(stream(Base, [S2_T06], on=False)) == [
        "第一步：", "收集资料。\n第二步：", "练习口语。\n第三步：", "复习所学内容以巩固记忆。"]
    assert texts(stream(Base, [S2_T02], on=False)) == [
        "第一步：", "收集资料。\n第二步：", "整理笔记。\n第三步：", "复习所学内容以巩固记忆。"]
    assert texts(stream(Trial, [S2_T06], on=True)) == [
        "第一步：", "收集资料。", "第二步：练习口语。", "第三步：复习所学内容以巩固记忆。"]
    assert texts(stream(Trial, [S2_T02], on=True)) == [
        "第一步：", "收集资料。", "第二步：整理笔记。", "第三步：复习所学内容以巩固记忆。"]
    # Long list items already have punctuation >= next_min_chars: unchanged.
    assert texts(stream(Trial, [S2_T01], on=True)) == texts(stream(Base, [S2_T01], on=False)) == [
        "第一步：", "明确本周学习目标。", "第二步：按计划执行并记录进度。", "第三步：复习所学内容以巩固记忆。"]
    assert "练习口语。\n第三步：" not in texts(stream(Trial, [S2_T06], on=True))


def test_fragmentation_invariance():
    rng = random.Random(57)
    samples = [
        S2_T01, S2_T02, S2_T06,
        "说明：\n第一步：\n第二步：  准备 材料。\n第三步：开始。",
        "预备：完成。\n第二步：" + " "*6 + "内容。\n第三步：结束。",
        "第一步：共3\n第二步：买2个苹果。\n第三部分：检查作业。",
        "开头。\n第100步：数值15:30与-3.5℃。\n第2条：https://example.org/a。",
        "普通多行。\n\n- 项目一\n- 项目二\n继续。",
        "他说：\n第一次：不是编号。\n第三步是“整理笔记”。\n结束。",
        "第一步：第一行\n第二步：\n第三步：继续。",
    ]
    for text in samples:
        whole = texts(stream(Trial, [text], on=True))
        variants = [[c for c in text], [text[i:i + 2] for i in range(0, len(text), 2)],
                    [text[i:i + 3] for i in range(0, len(text), 3)],
                    [text[i:i + 7] for i in range(0, len(text), 7)]]
        for _ in range(80):
            variants.append(random_deltas(text, rng))
        for ds in variants:
            got = texts(stream(Trial, ds, on=True))
            assert got == whole, (text, ds, got, whole)
        # Conservation: exact when no newline at a cut; whitespace-normalized
        # otherwise (existing _clean strips boundary whitespace). URLs invoke
        # the separate URL-notice rewrite by design.
        if "https://" not in text:
            joined = "".join(whole)
            assert re.sub(r"\s+", "", joined) == re.sub(r"\s+", "", text), (text, whole)
            if "\n" not in text:
                assert joined == text


def test_no_over_buffering_and_lookahead():
    # A label with long content still splits at the normal hard cap, never held
    # indefinitely. Lookahead is bounded by label + 4 spaces + 1 char.
    with patch.dict(os.environ, dict(ENV, CLAUSE_LIST_LABELS="1"), clear=False):
        s = Trial(3, 6, 8, 48)
        text = "第一步：收集。\n第二步：" + "很长内容没有标点" * 12 + "。"
        got = feed(s, list(text))
        assert "".join(got).replace("\n", "") == text.replace("\n", "")
        assert max(map(len, got)) <= 56, got
        assert len(got) >= 3
        # Degenerate/non-matching labels and excessive spaces use the old path.
        for edge in ["收集资料。\n第" + "一" * 20 + "：内容。\n结束。",
                     "收集资料。\n第二步：" + " " * 100 + "内容。\n结束。",
                     "收集资料。\n第二步：\n结束。",
                     "收集资料。\n第二步：。",
                     "收集资料。\n第二步：   ，后续。"]:
            base = texts(stream(Base, [edge], on=False))
            trial = texts(stream(Trial, [edge], on=True))
            assert trial == base, (edge, base, trial)
        # Flush emits whatever remains and resets the buffer.
        s = Trial(3, 6, 8, 48)
        first = [str(c) for c in s.feed("练习口语。\n第三步：")]
        tail = str(s.flush())
        if tail:
            first.append(tail)
        assert first and not s.buf and not str(s.flush())
        assert texts(stream(Trial, [S2_T06], on=True)) == [
            "第一步：", "收集资料。", "第二步：练习口语。", "第三步：复习所学内容以巩固记忆。"]


def test_ordinary_replies_unchanged():
    ordinary = [
        "天气怎么样？", "我喜欢吃苹果，价格为3.25元。", "当前时间是15:30，下午再见。",
        "气温大约是-12.5℃，今天很冷。", "请访问https://example.org/abc/123。",
        "回答是“中国近代史”，再给我一个例子。", "第二步是“整理笔记”，第四步是“检查作业”。",
        "他说“再见”", "第一步是“重读”。", "第一次：不是编号列表。",
        "第三步是“复习所学内容以巩固记忆”。", "Step 1: collect data.\nStep 2: practice.",
        "普通说明：\n1. 第一项\n2. 第二项\n请查看。", "总结：\n- 甲\n- 乙\n完成。",
        "第一步：明确本周学习目标。\n第二步：按计划执行并记录进度。",
        "时间是15:30。\n结论是：继续。", "编号为“ABC-123”，请确认。",
    ]
    for text in ordinary:
        a = stream(Base, [text], on=False)
        b = stream(Trial, [text], on=False)
        c = stream(Trial, [text], on=True)
        assert a == b, text
        assert texts(c) == texts(a), text
        if "第一步：" not in text:
            assert c == a, text
    # Flag off is byte-for-byte identical to Joint54 on every archived turn;
    # flag on changes only multiline Chinese numbered-list replies.
    checked = changed = files = 0
    changed_ids = []
    for path in sorted((ROOT / "runs").glob("*/voice.jsonl")):
        rows = []
        for line in path.read_text().splitlines():
            if line.strip():
                rows.append(json.loads(line))
        files += 1
        for row in rows:
            ds = [e["delta"] for _, e in row["events"] if e["type"] == "llm_delta"]
            if not ds:
                continue
            checked += 1
            off_base = stream(Base, ds, on=False)
            off_trial = stream(Trial, ds, on=False)
            on_trial = stream(Trial, ds, on=True)
            assert off_base == off_trial, (path.parent.name, row["id"])
            if texts(on_trial) != texts(off_trial):
                changed += 1
                changed_ids.append((path.parent.name, row["id"], texts(off_trial), texts(on_trial)))
                assert "\n第" in "".join(ds), (path.parent.name, row["id"])
                assert "".join(texts(on_trial)).replace("\n", "") == "".join(texts(off_trial)).replace("\n", "")
    assert files >= 100 and checked >= 1000 and changed > 0
    assert {item[1] for item in changed_ids} <= {"s2_t02", "s2_t06", "s2_t11"}, changed_ids
    print("archived files, turns, list-changed:", files, checked, changed)
    for item in changed_ids[:12]:
        print("changed", item[0], item[1], item[3])


if __name__ == "__main__":
    assert __debug__
    test_observed_cases()
    test_fragmentation_invariance()
    test_no_over_buffering_and_lookahead()
    test_ordinary_replies_unchanged()
    print("all list57 tests passed")
