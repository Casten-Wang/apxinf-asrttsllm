#!/usr/bin/env python3
"""Project norm check: every user question must go through the LLM.

Fails if any active nx-eval config explicitly enables GW_LOCAL_CALC or
GW_NO_TOOL_REPLY, or if the Joint65/Joint66/Joint67/Joint68 gateway still enables
the local calculation / no-tool routes. With `--run <voice.jsonl> ...`, also
validates that every turn in the run log took the normal LLM path (has
`llm_ttft_ms` and `llm_usage`, and no local-route markers).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BAD_ENV = ("GW_LOCAL_CALC", "GW_NO_TOOL_REPLY")
errors: list[str] = []

# Historical experiment configs are evidence and may retain old values.  Check
# the active candidate configs: J65/J66+ and any config naming an active
# Joint65/66/67/68 app variant.
ACTIVE_PREFIXES = ("Joint65", "Joint66", "Joint67", "Joint68")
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
    active = path.name in ("J65.json", "J66.json", "J67.json", "J68.json") or variant.startswith(ACTIVE_PREFIXES)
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
    if app.name in ("Joint65", "Joint66", "Joint67", "Joint68"):
        if not re.search(r"self\._calc\s*=\s*None", src):
            errors.append(f"{app.name}: self._calc is not hard-disabled")
        if not re.search(r"self\._no_tool\s*=\s*None", src):
            errors.append(f"{app.name}: self._no_tool is not hard-disabled")


def check_run(path: Path) -> tuple[int, int]:
    if not path.exists():
        errors.append(f"{path}: run log not found")
        return (0, 0)
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    llm_turns = 0
    for idx, row in enumerate(rows):
        m = row.get("metrics") or {}
        turn = row.get("id") or f"#{idx}"
        src = str(m.get("reply_source") or "")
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
    return (len(rows), llm_turns)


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
    total, llm_turns = check_run(p)
    if not errors and total:
        print(f"OK: {raw}: {llm_turns}/{total} turns used LLM path (llm_ttft_ms + llm_usage, no local-route markers).")

if errors:
    print("LLM-only norm violations:")
    for err in errors:
        print(" -", err)
    sys.exit(1)
print("OK: no active config enables local calculation/no-tool bypass; active candidates hard-disable them.")
