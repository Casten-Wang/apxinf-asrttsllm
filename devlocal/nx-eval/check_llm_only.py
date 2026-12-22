#!/usr/bin/env python3
"""Project norm check: every user question must go through the LLM.

Fails if any active nx-eval config explicitly enables GW_LOCAL_CALC or
GW_NO_TOOL_REPLY, or if an active Joint65..Joint80 gateway still enables the
local calculation / no-tool routes.  With `--run <voice.jsonl> ...`, also
validates that every turn in the run log took the normal LLM path (has
`llm_ttft_ms` and `llm_usage`, and no local-route markers).

The only non-LLM spoken response permitted by AGENTS.md is an interruption
protocol acknowledgement (barge-in stop/wait).  Such a turn must be explicitly
marked `reply_source=local_barge`, `barge_action` in {stop, wait},
`llm_generated=false`, no `calculation_op`, and the spoken text must be the
protocol acknowledgement "好的。" with a recorded barge-in event.  Any other
local reply (including local_no_tool, local_calculation, or unmarked local
barge) is a violation.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BAD_ENV = ("GW_LOCAL_CALC", "GW_NO_TOOL_REPLY")
ACTIVE_NAMES = tuple(f"J{n}" for n in range(65, 82)) + ("R4",)
ACTIVE_PREFIXES = tuple(f"Joint{n}" for n in range(65, 82)) + ("Round4",)
BARGE_ACTIONS = ("stop", "wait")
BARGE_ACK_TEXTS = ("好的。", "好的")
errors: list[str] = []

# Historical experiment configs are evidence and may retain old values.  Check
# the active candidate configs: J65..J80 and any config naming an active
# Joint65..Joint80 app variant.
for path in sorted(ROOT.glob("*.json")):
    if path.name.startswith(("catalog", "questions")):
        continue
    try:
        data = json.loads(path.read_text())
    except Exception:
        continue
    if not isinstance(data, dict):
        continue
    variant = str(data.get("APP_VARIANT", ""))
    active = path.stem in ACTIVE_NAMES or variant.startswith(ACTIVE_PREFIXES)
    if not active:
        continue
    for key in BAD_ENV:
        if str(data.get(key, "0")).strip() == "1":
            errors.append(f"{path.name}: {key}=1 (must be 0/absent)")

for app in sorted((ROOT / "apps").glob("*")):
    gw = app / "gateway" / "session_orchestrator.py"
    if not gw.exists():
        continue
    src = gw.read_text()
    # Active candidate apps must hard-disable local calculation and canned
    # no-tool replies.  Legacy snapshot apps are skipped only if they predate
    # the norm and are never used as the active candidate.
    if app.name.startswith(ACTIVE_PREFIXES):
        if not re.search(r"self\._calc\s*=\s*None", src):
            errors.append(f"{app.name}: self._calc is not hard-disabled")
        if not re.search(r"self\._no_tool\s*=\s*None", src):
            errors.append(f"{app.name}: self._no_tool is not hard-disabled")


def _permitted_barge_ack(row: dict, m: dict, src: str) -> bool:
    """True only for a protocol/safety interruption acknowledgement."""
    if src != "local_barge":
        return False
    if m.get("llm_generated") is not False:
        return False
    if m.get("calculation_op") is not None:
        return False
    if str(m.get("barge_action") or "") not in BARGE_ACTIONS:
        return False
    if not row.get("barge"):
        return False
    reply = str(row.get("reply") or "").strip()
    if reply not in BARGE_ACK_TEXTS:
        return False
    return True


def check_run(path: Path) -> tuple[int, int, int]:
    if not path.exists():
        errors.append(f"{path}: run log not found")
        return (0, 0, 0)
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    llm_turns = 0
    barge_acks = 0
    for idx, row in enumerate(rows):
        m = row.get("metrics") or {}
        turn = row.get("id") or f"#{idx}"
        src = str(m.get("reply_source") or "")
        if _permitted_barge_ack(row, m, src):
            barge_acks += 1
            continue
        bad_markers = []
        if src.startswith("local_"):
            bad_markers.append(f"reply_source={src}")
        if m.get("llm_generated") is False:
            bad_markers.append("llm_generated=false")
        if m.get("calculation_op") is not None:
            bad_markers.append(f"calculation_op={m.get('calculation_op')}")
        if bad_markers:
            errors.append(f"{path.name}:{turn}: local-route markers: {', '.join(bad_markers)}")
            continue
        missing = []
        if m.get("llm_ttft_ms") is None:
            missing.append("llm_ttft_ms")
        if not m.get("llm_usage"):
            missing.append("llm_usage")
        if missing:
            errors.append(f"{path.name}:{turn}: missing LLM-path fields: {', '.join(missing)}")
            continue
        llm_turns += 1
    return (len(rows), llm_turns, barge_acks)


run_args: list[str] = []
args = sys.argv[1:]
i = 0
while i < len(args):
    if args[i] == "--run":
        i += 1
        while i < len(args) and not args[i].startswith("--"):
            run_args.append(args[i])
            i += 1
        continue
    errors.append(f"unknown argument: {args[i]}")
    i += 1

if "--run" in sys.argv and not run_args:
    errors.append("--run requires at least one voice.jsonl path")

for raw in run_args:
    p = Path(raw)
    if not p.is_absolute():
        p = (ROOT / raw).resolve() if (ROOT / raw).exists() else Path.cwd() / raw
    total, llm_turns, barge_acks = check_run(p)
    if not errors and total:
        extra = f" + {barge_acks} permitted local_barge protocol ack(s)" if barge_acks else ""
        print(
            f"OK: {raw}: {llm_turns}/{total} turns used LLM path "
            f"(llm_ttft_ms + llm_usage, no local-route markers){extra}."
        )

if errors:
    print("LLM-only norm violations:")
    for err in errors:
        print(" -", err)
    sys.exit(1)
print("OK: no active config enables local calculation/no-tool bypass; active candidates hard-disable them.")
