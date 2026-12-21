#!/usr/bin/env python3
"""Verify our isolated stack cleanup; optionally remove only our own remote dirs."""
from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import socket
import subprocess
import time

STATE_ROOT = "/home/wwxq/apxopt/results/nx_system/final_v2/edge_20261218b"
WORK_ROOT = "/tmp/nx_edge2_20261218"
PORTS = [18400, 18401, 18402, 18403, 18404, 18405, 18406, 18407, 18408, 18409]
PROD_PORTS = [8100, 8101, 8102, 8103, 8104]


def bindable(port: int) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def pid_alive(pid: int) -> bool:
    if not pid or pid <= 0 or not os.path.isdir(f"/proc/{pid}"):
        return False
    try:
        st = open(f"/proc/{pid}/stat").read()
        rp = st.rfind(")")
        rest = st[rp + 2:].split() if rp >= 0 else []
        return not (rest and rest[0] == "Z")
    except Exception:
        return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--delete", action="store_true")
    args = ap.parse_args()
    out = {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}

    # 1) process check before deletion: our stack pid files
    pids = {}
    alive = {}
    for pf in glob.glob(os.path.join(STATE_ROOT, "stack", "*", "run", "*.pid")):
        try:
            pid = int(open(pf).read().strip())
        except Exception:
            pid = None
        key = os.path.join(os.path.basename(os.path.dirname(os.path.dirname(pf))), os.path.basename(pf))
        pids[key] = pid
        alive[key] = bool(pid and pid_alive(pid))
    out["stack_pids"] = pids
    out["stack_pids_alive"] = alive
    out["n_stack_pids_alive"] = sum(1 for v in alive.values() if v)

    # 2) active_run markers under our dirs (and harness stack dir read-only listing)
    markers = []
    for root in (STATE_ROOT, WORK_ROOT):
        for dirpath, dirnames, filenames in os.walk(root):
            for fn in filenames:
                if "active_run" in fn:
                    markers.append(os.path.join(dirpath, fn))
    out["active_run_markers_our_dirs"] = markers
    try:
        p = subprocess.run(
            ["bash", "-lc",
             "find /home/wwxq/apxopt/nx_harness/stack /tmp -maxdepth 2 -name '*active_run*' 2>/dev/null | head -20"],
            capture_output=True, text=True, timeout=15)
        out["active_run_markers_global_head"] = [x for x in p.stdout.splitlines() if x.strip()]
    except Exception as exc:
        out["active_run_markers_global_head"] = [f"ERR:{exc!r}"]

    # 3) our processes still present anywhere? (exclude grep/self)
    try:
        p = subprocess.run(
            ["bash", "-lc",
             "ps -eo pid,ppid,args | grep -E 'edge_20261218b|nx_edge2_20261218' | grep -v grep | grep -v verify_cleanup | grep -v followup_cleanup || true"],
            capture_output=True, text=True, timeout=15)
        out["processes_matching_our_dirs"] = [x.strip() for x in p.stdout.splitlines() if x.strip()]
    except Exception as exc:
        out["processes_matching_our_dirs"] = [f"ERR:{exc!r}"]

    # 4) isolated ports bindable?
    out["isolated_ports_bindable"] = {str(p): bindable(p) for p in PORTS}
    out["isolated_ports_all_free"] = all(out["isolated_ports_bindable"].values())

    # 5) production listener snapshot (read-only; we never touch prod)
    try:
        p = subprocess.run(["bash", "-lc", "ss -ltnp 2>/dev/null | grep -E ':(810[0-4])\\b' || true"],
                           capture_output=True, text=True, timeout=15)
        out["prod_ports_snapshot_8100_8104"] = [x.strip() for x in p.stdout.splitlines() if x.strip()]
    except Exception as exc:
        out["prod_ports_snapshot_8100_8104"] = [f"ERR:{exc!r}"]

    # 6) optional delete our own remote dirs (after all results copied locally)
    if args.delete:
        removed = []
        for d in (STATE_ROOT, WORK_ROOT):
            if os.path.exists(d):
                shutil.rmtree(d)
                removed.append(d)
        out["removed_dirs"] = removed
        out["exists_after_delete"] = {
            STATE_ROOT: os.path.exists(STATE_ROOT),
            WORK_ROOT: os.path.exists(WORK_ROOT),
        }
        out["isolated_ports_all_free_after_delete"] = all(bindable(p) for p in PORTS)
    print("CLEANUP_JSON=" + json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
