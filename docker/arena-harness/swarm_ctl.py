#!/usr/bin/env python3
"""Shared state and blackboard helper for the Arena multi-agent swarm.

The Python coordinator writes `.arena/swarm/state.json` and assigns a worker id
and challenge code through environment variables.  Workers use this CLI to
read the team state and append findings/blockers to the shared blackboard.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import sys
import time
from pathlib import Path
from typing import Any


def state_dir() -> Path:
    raw = os.environ.get("SWARM_STATE_DIR", "").strip()
    if raw:
        return Path(raw)
    return Path.cwd() / ".arena" / "swarm"


def state_path(directory: Path | None = None) -> Path:
    return (directory or state_dir()) / "state.json"


def board_path(directory: Path | None = None) -> Path:
    return (directory or state_dir()) / "board.jsonl"


def read_state(directory: Path | None = None) -> dict[str, Any]:
    path = state_path(directory)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def write_state(state: dict[str, Any], directory: Path | None = None) -> None:
    directory = directory or state_dir()
    directory.mkdir(parents=True, exist_ok=True)
    target = state_path(directory)
    temp = directory / f".state.{os.getpid()}.tmp"
    temp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, target)


def append_note(
    worker: str,
    challenge: str,
    kind: str,
    text: str,
    *,
    directory: Path | None = None,
) -> dict[str, Any]:
    directory = directory or state_dir()
    directory.mkdir(parents=True, exist_ok=True)
    record = {
        "ts": round(time.time(), 3),
        "worker": (worker or os.environ.get("SWARM_WORKER_ID", "unknown")).strip() or "unknown",
        "challenge": (challenge or os.environ.get("SWARM_ASSIGNED_CHALLENGE", "")).strip(),
        "kind": (kind or "finding").strip()[:32] or "finding",
        "text": str(text).strip()[:4000],
    }
    line = json.dumps(record, ensure_ascii=False) + "\n"
    with open(board_path(directory), "a", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            handle.write(line)
            handle.flush()
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    return record


def read_board(
    *,
    directory: Path | None = None,
    challenge: str | None = None,
    limit: int = 30,
) -> list[dict[str, Any]]:
    path = board_path(directory)
    entries: list[dict[str, Any]] = []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_SH)
            try:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        item = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(item, dict):
                        continue
                    if challenge and item.get("challenge") != challenge:
                        continue
                    entries.append(item)
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except OSError:
        return []
    if limit > 0:
        return entries[-limit:]
    return entries


def _remaining_text(state: dict[str, Any]) -> str:
    deadline = state.get("attempt_deadline")
    if not isinstance(deadline, (int, float)):
        return "deadline unknown"
    deadline_text = time.strftime("%Y-%m-%d %H:%M:%S %Z", time.localtime(deadline))
    remaining_min = max(0, int((deadline - time.time()) // 60))
    return f"{deadline_text} ({remaining_min}m remaining)"


def _worker_line(worker_id: str, info: Any) -> str:
    if not isinstance(info, dict):
        return f" - {worker_id}: unknown"
    status = info.get("state") or "unknown"
    challenge = info.get("challenge") or {}
    if isinstance(challenge, dict):
        code = challenge.get("unique_code") or challenge.get("code") or ""
        title = challenge.get("title") or challenge.get("name") or ""
    else:
        code, title = str(challenge), ""
    target = f" {code} {title}".rstrip() if code else ""
    return f" - {worker_id}: {status}{target}"


def _format_note(item: dict[str, Any]) -> str:
    ts = item.get("ts")
    stamp = time.strftime("%H:%M:%S", time.localtime(ts)) if isinstance(ts, (int, float)) else "?"
    worker = item.get("worker") or "?"
    challenge = item.get("challenge") or "-"
    kind = item.get("kind") or "note"
    text = str(item.get("text") or "").replace("\n", " ")[:1200]
    return f" [{stamp}] {worker} [{challenge}] {kind}: {text}"


def print_status(state: dict[str, Any], assigned: str) -> None:
    worker = os.environ.get("SWARM_WORKER_ID", "worker")
    print(f"Worker: {worker}; assigned challenge: {assigned or '(none)'}")
    print(f"Swarm size: {state.get('swarm_size', '?')}; deadline: {_remaining_text(state)}")
    workers = state.get("workers") or {}
    print("Team assignments:")
    for worker_id in sorted(workers):
        print(_worker_line(worker_id, workers[worker_id]))


def cmd_status(args: argparse.Namespace) -> int:
    state = read_state()
    assigned = os.environ.get("SWARM_ASSIGNED_CHALLENGE", "").strip()
    if not assigned:
        info = (state.get("workers") or {}).get(os.environ.get("SWARM_WORKER_ID", "worker")) or {}
        challenge = info.get("challenge") if isinstance(info, dict) else None
        if isinstance(challenge, dict):
            assigned = str(challenge.get("unique_code") or challenge.get("code") or "")
    print_status(state, assigned)
    return 0


def cmd_context(args: argparse.Namespace) -> int:
    state = read_state()
    assigned = os.environ.get("SWARM_ASSIGNED_CHALLENGE", "").strip()
    if not assigned:
        info = (state.get("workers") or {}).get(os.environ.get("SWARM_WORKER_ID", "worker")) or {}
        challenge = info.get("challenge") if isinstance(info, dict) else None
        if isinstance(challenge, dict):
            assigned = str(challenge.get("unique_code") or challenge.get("code") or "")
    print_status(state, assigned)
    print("\nRecent notes for your assigned challenge:")
    notes = read_board(challenge=assigned, limit=max(1, args.limit)) if assigned else []
    if notes:
        for item in notes:
            print(_format_note(item))
    else:
        print(" (none yet)")
    print("\nLatest shared notes across the swarm:")
    recent = read_board(limit=max(1, args.limit))
    if recent:
        for item in recent:
            print(_format_note(item))
    else:
        print(" (none yet)")
    print("\nUse `swarm-ctl note --kind finding|idea|blocker|status \"...\"` to share conclusions.")
    return 0


def cmd_board(args: argparse.Namespace) -> int:
    challenge = args.challenge or None
    if not challenge and args.current:
        challenge = os.environ.get("SWARM_ASSIGNED_CHALLENGE", "").strip() or None
    entries = read_board(challenge=challenge, limit=max(1, args.limit))
    if not entries:
        print("(no notes)")
        return 0
    for item in entries:
        print(_format_note(item))
    return 0


def cmd_note(args: argparse.Namespace) -> int:
    text = " ".join(args.text).strip()
    if not text:
        print("note needs text", file=sys.stderr)
        return 2
    challenge = args.challenge or os.environ.get("SWARM_ASSIGNED_CHALLENGE", "").strip()
    worker = os.environ.get("SWARM_WORKER_ID", "worker")
    record = append_note(worker, challenge, args.kind, text)
    print(f"recorded [{record['kind']}] for {record['challenge'] or '-'} by {record['worker']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="swarm-ctl", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("context", help="show assignment, team state, and recent notes")
    p.add_argument("--limit", type=int, default=8)
    p.set_defaults(func=cmd_context)

    p = sub.add_parser("status", help="show current worker assignments")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("board", help="show recent shared blackboard notes")
    p.add_argument("--challenge", default="")
    p.add_argument("--current", action="store_true", help="use SWARM_ASSIGNED_CHALLENGE")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_board)

    p = sub.add_parser("note", help="append a finding, idea, blocker, or status note")
    p.add_argument("--kind", default="finding", help="finding|idea|blocker|status (default: finding)")
    p.add_argument("--challenge", default="", help="override the assigned challenge code")
    p.add_argument("text", nargs="+")
    p.set_defaults(func=cmd_note)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
