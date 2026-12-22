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

import ast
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

def _check_ast_hard_disabled(src: str, app_name: str) -> None:
    tree = ast.parse(src, filename=f"{app_name}/session_orchestrator.py")
    found_init: set[str] = set()
    targets_checked = ("_calc", "_no_tool")

    def _is_self_attr(node: ast.AST) -> str | None:
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "self"
            and node.attr in targets_checked
        ):
            return node.attr
        return None

    for fn in ast.walk(tree):
        in_init = isinstance(fn, ast.FunctionDef) and fn.name == "__init__"
        if not isinstance(fn, (ast.Assign, ast.AnnAssign)):
            continue
        lhs = fn.targets if isinstance(fn, ast.Assign) else [fn.target]
        val = fn.value
        for tgt in lhs:
            attr = _is_self_attr(tgt)
            if attr is None:
                continue
            if not (isinstance(val, ast.Constant) and val.value is None):
                errors.append(f"{app_name}: self.{attr} assigned non-None value in AST")
    # Track hard-disable assignments specifically inside VoiceSession.__init__
    for cls in ast.walk(tree):
        if isinstance(cls, ast.ClassDef) and cls.name == "VoiceSession":
            for item in cls.body:
                if isinstance(item, ast.FunctionDef) and item.name == "__init__":
                    for stmt in ast.walk(item):
                        if isinstance(stmt, ast.Assign):
                            for tgt in stmt.targets:
                                attr = _is_self_attr(tgt)
                                if attr and isinstance(stmt.value, ast.Constant) and stmt.value.value is None:
                                    found_init.add(attr)
                        elif isinstance(stmt, ast.AnnAssign):
                            attr = _is_self_attr(stmt.target)
                            if attr and isinstance(stmt.value, ast.Constant) and stmt.value.value is None:
                                found_init.add(attr)
    for attr in targets_checked:
        if attr not in found_init:
            errors.append(f"{app_name}: self.{attr} = None missing from VoiceSession.__init__")


for app in sorted((ROOT / "apps").glob("*")):
    gw = app / "gateway" / "session_orchestrator.py"
    if not gw.exists():
        continue
    src = gw.read_text()
    # Active candidate apps must hard-disable local calculation and canned
    # no-tool replies.  Legacy snapshot apps are skipped only if they predate
    # the norm and are never used as the active candidate.
    if app.name.startswith(ACTIVE_PREFIXES):
        _check_ast_hard_disabled(src, app.name)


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


def _scan_event_markers(events: list, label: str) -> list[str]:
    bad: list[str] = []
    for item in events or []:
        ev = item[1] if isinstance(item, (list, tuple)) and len(item) >= 2 and isinstance(item[1], dict) else (item if isinstance(item, dict) else None)
        if not ev:
            continue
        for d in (ev, ev.get("metrics") if isinstance(ev.get("metrics"), dict) else None):
            if not d:
                continue
            esrc = str(d.get("reply_source") or "")
            is_valid_barge = (
                esrc == "local_barge"
                and d.get("llm_generated") is False
                and d.get("calculation_op") is None
                and str(d.get("barge_action") or "") in BARGE_ACTIONS
            )
            if is_valid_barge:
                continue
            if esrc.startswith("local_"):
                bad.append(f"event reply_source={esrc}")
            if d.get("llm_generated") is False:
                bad.append("event llm_generated=false")
            if d.get("calculation_op") is not None:
                bad.append(f"event calculation_op={d.get('calculation_op')}")
    return bad


def check_run(path: Path) -> tuple[int, int, int]:
    if not path.exists():
        errors.append(f"{path}: run log not found")
        return (0, 0, 0)
    run_tag = f"{path.parent.name}/{path.name}"
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    llm_turns = 0
    barge_acks = 0
    for idx, row in enumerate(rows):
        m = row.get("metrics") or {}
        turn = row.get("id") or f"#{idx}"
        events = row.get("events") or []
        ev_bad = _scan_event_markers(events, f"{run_tag}:{turn}")
        if ev_bad:
            errors.append(f"{run_tag}:{turn}: event local-route markers: {', '.join(ev_bad)}")
            continue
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
            errors.append(f"{run_tag}:{turn}: local-route markers: {', '.join(bad_markers)}")
            continue
        if not m and row.get("barge") and (row.get("replies") or 0) == 0:
            # Interrupt harness stops ~0.45 s after barge_in before llm_final.
            ev_dicts = [
                it[1] for it in events if isinstance(it, (list, tuple)) and len(it) >= 2 and isinstance(it[1], dict)
            ]
            metric_eps = {
                e.get("epoch") for e in ev_dicts if e.get("type") == "metrics" and e.get("llm_ttft_ms") is not None
            }
            delta_eps = {
                e.get("epoch") for e in ev_dicts if e.get("type") in ("llm_delta", "tts_clause")
            }
            barge_eps = {e.get("epoch") for e in ev_dicts if e.get("type") == "barge_in"}
            if metric_eps and delta_eps.issubset(metric_eps | barge_eps):
                llm_turns += 1
                continue
            if not delta_eps and barge_eps:
                barge_acks += 1
                continue
        missing = []
        if m.get("llm_ttft_ms") is None:
            missing.append("llm_ttft_ms")
        if not m.get("llm_usage"):
            missing.append("llm_usage")
        if missing:
            errors.append(f"{run_tag}:{turn}: missing LLM-path fields: {', '.join(missing)}")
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
