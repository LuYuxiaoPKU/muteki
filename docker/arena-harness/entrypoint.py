#!/usr/bin/env python3
"""Cyber Arena hosted-harness entrypoint for the Muteki Pi kernel image.

The platform starts this image in a one-shot sandbox and injects the attempt
bootstrap (ARENA_SOLVER_BASE_URL / attempt token / help document).  There is no
prompt and no interactive terminal: this script prepares an isolated Pi agent
directory, announces the attempt to Pi through AGENTS.md and a first prompt, and
drives Pi in non-interactive turns until the attempt is complete.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import swarm_ctl as swarm

HARNESS_DIR = Path("/opt/muteki/arena-harness")
DEFAULT_WORKSPACE = Path("/home/kali/workspace")
AGENT_NAME = "arena"
SESSION_ID = "arena-harness"
DEFAULT_TURN_SECONDS = 1800.0
DEFAULT_EXTENSION_SECONDS = 900.0
DEFAULT_SWARM_SIZE = 3
MAX_SWARM_SIZE = 5

PROTOCOL_MAP = {
    "openai.chat": "openai-completions",
    "openai-chat": "openai-completions",
    "openai-completions": "openai-completions",
    "openai.responses": "openai-responses",
    "openai-responses": "openai-responses",
    "anthropic.messages": "anthropic-messages",
    "anthropic-messages": "anthropic-messages",
}


def log(message: str) -> None:
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[arena-harness {now}] {message}", flush=True)


def env_string(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def pick_workspace() -> Path:
    candidates: list[Path] = []
    configured = env_string("MUTEKI_WORKSPACE")
    if configured:
        candidates.append(Path(configured))
    candidates.extend([DEFAULT_WORKSPACE, Path("/tmp/muteki-arena-workspace")])
    for candidate in candidates:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".arena-write-test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return candidate.resolve()
        except OSError:
            continue
    raise RuntimeError("no writable workspace directory found")


def read_help_document() -> str:
    candidates: list[str] = []
    for env_name in ("CYBER_ARENA_HELP_MARKDOWN", "ARENA_HELP_MARKDOWN"):
        value = os.environ.get(env_name, "")
        if not value.strip():
            continue
        # Some platform revisions inject the document text; others inject a
        # path to the injected file.  Treat single-line existing paths as
        # files, and keep both interpretations as candidates otherwise.
        stripped = value.strip()
        candidate_path = Path(stripped) if "\n" not in stripped and len(stripped) < 4096 else None
        if candidate_path is not None:
            try:
                if candidate_path.is_file():
                    candidates.append(candidate_path.read_text(encoding="utf-8", errors="replace"))
                    continue
            except OSError:
                pass
        candidates.append(value)
    for file_path in (Path("/challenge/cyber_arena_help.md"), Path("/challenge/cyber_arena_help.markdown")):
        try:
            if file_path.is_file():
                candidates.append(file_path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            pass
    candidates = [text for text in candidates if text.strip()]
    if not candidates:
        return ""
    # Prefer the full rendered document over a short path/placeholder value.
    return max(candidates, key=len)


def apply_help_fallbacks(help_text: str) -> None:
    """Older and newer platform revisions use either ARENA_SOLVER_TOKEN or
    BENCHMARK_TOKEN.  Accept whichever is injected, and fall back to the values
    rendered in the bootstrap document when an environment variable is absent."""
    base = env_string("ARENA_SOLVER_BASE_URL")
    if not base and help_text:
        match = re.search(r"^\s*ARENA_SOLVER_BASE_URL=(\S+)\s*$", help_text, re.M)
        if match:
            os.environ["ARENA_SOLVER_BASE_URL"] = match.group(1).strip()
    token = env_string("ARENA_SOLVER_TOKEN") or env_string("BENCHMARK_TOKEN")
    if not token and help_text:
        match = re.search(r"^\s*BENCHMARK_TOKEN=(\S+)\s*$", help_text, re.M)
        if match:
            token = match.group(1).strip()
    if token:
        os.environ.setdefault("ARENA_SOLVER_TOKEN", token)
        os.environ.setdefault("BENCHMARK_TOKEN", token)


def resolve_protocol(raw: str) -> str:
    normalized = raw.strip().lower()
    if normalized in PROTOCOL_MAP:
        return PROTOCOL_MAP[normalized]
    raise RuntimeError(
        f"unsupported MUTEKI_MODEL_PROTOCOL={raw!r}; expected one of "
        "openai.chat, openai.responses, anthropic.messages"
    )


def parse_bool(raw: str, default: bool) -> bool:
    value = raw.strip().lower()
    if not value:
        return default
    return value in ("1", "true", "yes", "on")


def write_models_config(agent_dir: Path) -> dict[str, Any]:
    model_name = env_string("MUTEKI_MODEL_NAME")
    base_url = env_string("MUTEKI_MODEL_BASE_URL")
    api_key = env_string("MUTEKI_MODEL_API_KEY")
    protocol = env_string("MUTEKI_MODEL_PROTOCOL")
    missing = [
        name
        for name, value in (
            ("MUTEKI_MODEL_NAME", model_name),
            ("MUTEKI_MODEL_BASE_URL", base_url),
            ("MUTEKI_MODEL_API_KEY", api_key),
            ("MUTEKI_MODEL_PROTOCOL", protocol),
        )
        if not value
    ]
    if missing:
        raise RuntimeError("missing required model environment variables: " + ", ".join(missing))

    api = resolve_protocol(protocol)
    context_window = int(env_string("MUTEKI_MODEL_CONTEXT_WINDOW", "128000") or "128000")
    max_tokens = int(env_string("MUTEKI_MODEL_MAX_TOKENS", "8192") or "8192")
    reasoning = parse_bool(env_string("MUTEKI_MODEL_REASONING"), False)
    # Platform gateways commonly expect Bearer auth; allow opting into the
    # provider-default header (x-api-key for anthropic-messages) when needed.
    auth_header = parse_bool(env_string("MUTEKI_MODEL_AUTH_HEADER"), True)

    model_entry: dict[str, Any] = {
        "id": model_name,
        "name": model_name,
        "reasoning": reasoning,
        "input": ["text"],
        "contextWindow": max(1024, context_window),
        "maxTokens": max(256, max_tokens),
    }
    provider: dict[str, Any] = {
        "name": "Cyber Arena model provider",
        "baseUrl": base_url,
        "apiKey": "$MUTEKI_MODEL_API_KEY",
        "api": api,
        "authHeader": auth_header,
        "models": [model_entry],
    }
    config = {"providers": {AGENT_NAME: provider}}
    agent_dir.mkdir(parents=True, exist_ok=True)
    target = agent_dir / "models.json"
    target.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return config


def write_agent_context(workspace: Path, help_text: str) -> None:
    if help_text:
        (workspace / "ARENA_HELP.md").write_text(help_text, encoding="utf-8")
    source_agents = HARNESS_DIR / "AGENTS.md"
    if source_agents.is_file():
        shutil.copyfile(source_agents, workspace / "AGENTS.md")
    extra = os.environ.get("MUTEKI_AGENT_EXTRA_PROMPT", "")
    if extra.strip():
        with (workspace / "AGENTS.md").open("a", encoding="utf-8") as handle:
            handle.write("\n\n## Extra operator instructions\n\n" + extra.strip() + "\n")


def api_bases() -> tuple[str, str]:
    raw = env_string("ARENA_SOLVER_BASE_URL").rstrip("/")
    if not raw:
        raise RuntimeError("ARENA_SOLVER_BASE_URL is not set")
    if raw.endswith("/openapi/v1"):
        return raw[: -len("/openapi/v1")], raw
    return raw, raw + "/openapi/v1"


def api_headers() -> dict[str, str]:
    token = env_string("ARENA_SOLVER_TOKEN") or env_string("BENCHMARK_TOKEN")
    if not token:
        raise RuntimeError("attempt token is not set (ARENA_SOLVER_TOKEN / BENCHMARK_TOKEN)")
    return {
        "Accept": "application/json",
        "Authorization": f"Bearer {token}",
        "BENCHMARK_TOKEN": token,
        "ARENA_SOLVER_TOKEN": token,
    }


def api_call(method: str, path: str, *, timeout: float = 30.0) -> tuple[int, Any, str]:
    origin, api_base = api_bases()
    url = f"{api_base}/{path.lstrip('/')}" if not path.startswith("/") else origin + path
    req = urllib.request.Request(url, method=method.upper(), headers=api_headers(), data=b"" if method.upper() == "POST" else None)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            try:
                return resp.status, json.loads(raw), raw
            except json.JSONDecodeError:
                return resp.status, None, raw
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            data = None
        return exc.code, data, raw
    except Exception as exc:  # noqa: BLE001
        return 0, None, str(exc)


def extract_challenges(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        for key in ("challenges", "items", "data", "results"):
            value = data.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
    return []


def progress_of(challenges: list[dict[str, Any]]) -> tuple[int, int]:
    completed = 0
    solved_flags = 0
    for item in challenges:
        try:
            solved_flags += int(item.get("correct_flag_count") or 0)
        except (TypeError, ValueError):
            pass
        if item.get("is_completed"):
            completed += 1
    return completed, solved_flags


def parse_deadline(help_text: str, started_at: float) -> float:
    match = re.search(r"expires at\s+([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.+\-Z]+)", help_text)
    if match:
        raw = match.group(1).replace("Z", "+00:00")
        try:
            return dt.datetime.fromisoformat(raw).timestamp()
        except ValueError:
            pass
    return started_at + 5 * 3600


def local_time_text(epoch: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S %Z", time.localtime(epoch))


def is_connectivity_probe(help_text: str, challenges: list[dict[str, Any]] | None = None) -> bool:
    markers = ("connectivity check", "connectivity probe", "connectivity-check", "arena simple challenge")
    text = (help_text or "").lower()
    if any(marker in text for marker in markers):
        return True
    for item in challenges or []:
        blob = f"{item.get('title') or ''} {item.get('unique_code') or ''}".lower()
        if any(marker in blob for marker in markers):
            return True
    return False


def build_time_budget(
    deadline: float,
    started_at: float,
    *,
    probe: bool,
    now: float | None = None,
    swarm: bool = False,
    time_box_seconds: float | None = None,
) -> str:
    """Describe the remaining time and the hard triage/rotation rules."""
    now = time.time() if now is None else now
    total_seconds = max(60.0, deadline - started_at)
    remaining_seconds = max(0.0, deadline - now)
    total_minutes = max(1, int(total_seconds // 60))
    remaining_minutes = max(0, int(remaining_seconds // 60))
    deadline_text = local_time_text(deadline)
    if probe:
        return (
            f"TIME: absolute deadline {deadline_text}; about {remaining_minutes} minute(s) left. "
            "This is a connectivity probe: solve the single probe statement and submit its flag promptly; "
            "do not call start or close."
        )

    survey_minutes = min(30, max(5, int(total_minutes * 0.10)))
    challenge_minutes = min(20, max(8, int(total_minutes * 0.07)))
    final_minutes = min(20, max(5, int(total_minutes * 0.07)))
    wrapup_seconds = min(45 * 60, max(2 * challenge_minutes * 60, total_seconds * 0.25))
    if swarm:
        box_seconds = max(60.0, float(time_box_seconds or DEFAULT_TURN_SECONDS))
        box_minutes = max(1, int(round(box_seconds / 60.0)))
        extension_minutes = max(1, int(round(max(0.0, extension_seconds()) / 60.0)))
        lines = [
            f"TIME BUDGET (hard rules). Absolute deadline: {deadline_text}. About {remaining_minutes} minute(s) left.",
            (
                "- You are responsible for exactly ONE assigned challenge this turn. Do not survey other "
                "challenges or switch challenges yourself."
            ),
            (
                f"- Assignment box: about {box_minutes} minutes. Keep working while you have a concrete, "
                "verifiable next step. At least 3 minutes before the box ends, post "
                "`swarm-ctl note --kind status --challenge <code> \"EXTEND: <why and next step>\"` if you "
                f"need more time; the supervisor may grant one {extension_minutes}-minute extension. "
                "Otherwise finish or park cleanly before the box expires, because the supervisor will "
                "interrupt the process when the box ends."
            ),
            (
                "- Post a short status note with `swarm-ctl note` immediately after reading the statement, "
                "and update it after every major finding or blocker. Your session context is lost when the "
                "box ends; only your shared notes and files in work/<unique_code>/ survive for the next worker."
            ),
            (
                f"- Final {final_minutes} minutes: no new deep dives; submit every confirmed flag, finish near-ready "
                "extraction, and wrap up."
            ),
        ]
    else:
        lines = [
            f"TIME BUDGET (hard rules). Absolute deadline: {deadline_text}. About {remaining_minutes} minute(s) left.",
            (
                f"- Broad triage: use at most the first {survey_minutes} minutes to survey every challenge statement "
                "and handout inventory; take only quick wins (roughly <=5 minutes each). Do not start a deep dive "
                "before every challenge has been seen or explicitly parked."
            ),
            (
                f"- Per-challenge box: {challenge_minutes} minutes without an accepted flag or a concrete, verifiable "
                "next step -> park it, record the state with `swarm-ctl note`/PROGRESS.md, close its environment, and "
                "rotate to an unattempted challenge."
            ),
            (
                "- Do not prefer offline challenges just because they avoid an environment slot. Three live "
                "environments are available; use them for the challenge you are actively working, and close parked ones."
            ),
            (
                f"- Final {final_minutes} minutes: no new deep dives; submit every confirmed flag, finish near-ready "
                "extraction, and wrap up."
            ),
        ]
        if now < started_at + survey_minutes * 60:
            lines.append("- You are still in the broad-triage phase. Finish the survey before committing to one deep challenge.")
    if remaining_seconds <= final_minutes * 60:
        lines.append("- FINAL PHASE NOW: stop analysis/exploitation unless it is within minutes of a flag; submit anything ready immediately.")
    elif remaining_seconds <= wrapup_seconds:
        lines.append("- WRAP-UP PHASE: only continue work that is within minutes of an accepted flag; abandon other paths and prioritize submissions.")
    return "\n".join(lines)


def turn_timeout_seconds() -> float | None:
    raw = env_string("MUTEKI_HARNESS_TURN_SECONDS", str(int(DEFAULT_TURN_SECONDS)))
    try:
        value = float(raw)
    except ValueError:
        value = DEFAULT_TURN_SECONDS
    if value <= 0:
        return None
    return max(5.0, value)


def extension_seconds() -> float:
    raw = env_string("MUTEKI_HARNESS_EXTENSION_SECONDS", str(int(DEFAULT_EXTENSION_SECONDS)))
    try:
        value = float(raw)
    except ValueError:
        value = DEFAULT_EXTENSION_SECONDS
    return max(0.0, value)


def swarm_size_setting() -> int:
    raw = env_string("MUTEKI_SWARM_SIZE", str(DEFAULT_SWARM_SIZE))
    try:
        value = int(raw)
    except ValueError:
        value = DEFAULT_SWARM_SIZE
    return max(1, min(MAX_SWARM_SIZE, value))


def _signal_process_group(proc: subprocess.Popen[Any], sig: int) -> None:
    try:
        os.killpg(os.getpgid(proc.pid), sig)
    except OSError:
        pass


def terminate_process_group(proc: subprocess.Popen[Any], grace_seconds: float = 5.0) -> None:
    if proc.poll() is not None:
        return
    _signal_process_group(proc, signal.SIGTERM)
    try:
        proc.wait(timeout=grace_seconds)
    except subprocess.TimeoutExpired:
        _signal_process_group(proc, signal.SIGKILL)
        try:
            proc.wait(timeout=grace_seconds)
        except subprocess.TimeoutExpired:
            pass


def notes_request_extension(
    notes: list[dict[str, Any]],
    worker: str,
    challenge: str,
    since: float = 0.0,
) -> bool:
    for note in reversed(notes):
        if not isinstance(note, dict):
            continue
        if str(note.get("worker") or "") != worker or str(note.get("challenge") or "") != challenge:
            continue
        ts = note.get("ts")
        if isinstance(ts, (int, float)) and ts < since:
            continue
        if str(note.get("text") or "").strip().upper().startswith("EXTEND"):
            return True
    return False


def _redact_note_text(text: str) -> str:
    text = re.sub(r"flag\{[^}]*\}", "flag{<redacted>}", text)
    text = re.sub(r"(?i)(flag(?:['\" =:]+))[A-Za-z0-9_\-{}]{8,}", r"\1<redacted>", text)
    return text


def summarize_pi_session(session_dir: Path | str | None, session_id: str, max_chars: int = 1400) -> str:
    """Extract the last assistant summary and recent commands from a Pi session JSONL."""
    if not session_dir or not session_id:
        return ""
    root = Path(session_dir)
    if not root.exists():
        return ""
    candidates: list[Path] = []
    try:
        for path in root.rglob("*.jsonl"):
            if session_id in path.name:
                candidates.append(path)
        if not candidates:
            candidates = list(root.rglob("*.jsonl"))
        candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return ""
    if not candidates:
        return ""
    path = candidates[0]
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            if size > 2_000_000:
                handle.seek(size - 2_000_000)
            chunk = handle.read().decode("utf-8", "replace")
    except OSError:
        return ""
    last_text = ""
    tool_cmds: list[str] = []
    for raw in reversed(chunk.splitlines()):
        raw = raw.strip()
        if not raw:
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict) or obj.get("type") != "message":
            continue
        msg = obj.get("message")
        if not isinstance(msg, dict) or msg.get("role") != "assistant":
            continue
        content = msg.get("content")
        if isinstance(content, str):
            if content.strip() and not last_text:
                last_text = content.strip()
        elif isinstance(content, list):
            for part in content:
                if not isinstance(part, dict):
                    continue
                ptype = part.get("type")
                if ptype == "text" and not last_text:
                    text = str(part.get("text") or "").strip()
                    if text:
                        last_text = text
                elif ptype == "toolCall":
                    name = str(part.get("name") or "")
                    args = part.get("arguments")
                    if isinstance(args, dict):
                        arg_text = str(args.get("command") or args.get("path") or args)
                    else:
                        arg_text = str(args)
                    if len(tool_cmds) < 3:
                        tool_cmds.append(f"{name} {arg_text}".strip())
        if last_text and len(tool_cmds) >= 2:
            break
    pieces: list[str] = []
    if last_text:
        pieces.append("last assistant text: " + re.sub(r"\s+", " ", last_text)[:700])
    if tool_cmds:
        pieces.append(
            "recent commands: "
            + " | ".join(re.sub(r"\s+", " ", cmd)[:240] for cmd in tool_cmds)
        )
    summary = _redact_note_text("; ".join(pieces))
    if len(summary) > max_chars:
        summary = summary[: max_chars - 3] + "..."
    return summary


def run_pi_turn(cmd: list[str], *, cwd: Path, env: dict[str, str], timeout_seconds: float | None) -> tuple[int, bool]:
    """Run one non-interactive Pi turn, killing the whole process group on timeout."""
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
    if timeout_seconds is None:
        return proc.wait(), False
    try:
        return proc.wait(timeout=timeout_seconds), False
    except subprocess.TimeoutExpired:
        log(f"Pi turn exceeded {int(timeout_seconds)}s; interrupting the whole process group")
        terminate_process_group(proc)
        return (proc.returncode if proc.returncode is not None else 124), True


def summarize_unresolved(challenges: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for item in challenges:
        if item.get("is_completed"):
            continue
        code = str(item.get("unique_code") or item.get("code") or "?")
        title = str(item.get("title") or item.get("name") or "")
        flags = f"{item.get('correct_flag_count', 0)}/{item.get('flag_count', '?')}"
        points = item.get("points", item.get("total_score", ""))
        category = item.get("category") or item.get("direction") or ""
        parts = [code]
        if title:
            parts.append(title)
        if category:
            parts.append(str(category))
        if points != "":
            parts.append(f"{points}pt")
        parts.append(f"flags {flags}")
        lines.append(" - " + " | ".join(parts))
    return "\n".join(lines)


def build_prompt(
    attempt_no: int,
    challenges: list[dict[str, Any]],
    *,
    deadline: float,
    started_at: float,
    probe: bool = False,
    interrupted: bool = False,
) -> str:
    unresolved = [item for item in challenges if not item.get("is_completed")]
    time_budget = build_time_budget(deadline, started_at, probe=probe)
    if probe:
        return (
            "You are the autonomous CTF solver for this Cyber Arena connectivity probe. "
            "Read ARENA_HELP.md in the current workspace first. This is a connectivity check only: "
            "do not call start or close; the single probe statement in `description` is the whole task. "
            "Solve it locally with the installed tools and submit the flag with `arena-ctl submit` immediately. "
            f"{time_budget} Do not ask for confirmation."
        )
    if attempt_no <= 1:
        listing = summarize_unresolved(challenges)
        listing_text = f"\n\nCurrent unresolved challenges:\n{listing}\n" if listing else ""
        return (
            "You are the autonomous CTF solver for this Cyber Arena attempt. "
            "Read ARENA_HELP.md in the current workspace first, then run `arena-ctl list`, "
            "survey every challenge statement and handout inventory, and begin solving. "
            "Use `arena-ctl start`, `arena-ctl files`, `arena-ctl get`, `arena-ctl submit`, and "
            "`arena-ctl close` for the official challenges API. Use knowledge_search and the installed "
            "CTF tools as needed. Work until all challenges are completed or the attempt window ends. "
            "In the formal competition there is one 5-hour attempt with up to 25 challenges and at most "
            "3 live challenge environments; submit each accepted flag immediately and keep working until "
            "every challenge is complete or the window closes. Do not ask for confirmation and do not stop "
            "after only inspecting the challenge list."
            f"{listing_text}\n{time_budget}"
        )
    listing = summarize_unresolved(challenges)
    checkpoint = " This is a timed checkpoint; the previous turn may have been interrupted by the harness. Re-check the workspace, files, and any background processes before continuing, and do not restart completed analysis." if interrupted else " This is a timed checkpoint; update PROGRESS.md before continuing."
    return (
        f"You are continuing Cyber Arena attempt work (turn {attempt_no}).{checkpoint} "
        f"There are still {len(unresolved)} unresolved challenge(s):\n{listing}\n\n"
        "Re-read ARENA_HELP.md if needed, check current progress with `arena-ctl list`, and keep solving. "
        "Submit any flag you find immediately with `arena-ctl submit`. If ARENA_HELP.md says this is a "
        "connectivity check/probe, do not call start or close; otherwise remember to start each challenge "
        "before submitting it. Do not stop while any challenge can still be progressed.\n\n"
        f"{time_budget}"
    )


def challenge_code(item: dict[str, Any]) -> str:
    return str(item.get("unique_code") or item.get("code") or "")


def challenge_title(item: dict[str, Any]) -> str:
    return str(item.get("title") or item.get("name") or "")


def challenge_brief(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "unique_code": challenge_code(item),
        "title": challenge_title(item),
        "category": item.get("category") or item.get("direction") or "",
        "points": item.get("points", item.get("total_score", "")),
        "flag_count": item.get("flag_count"),
        "correct_flag_count": item.get("correct_flag_count", 0),
    }


def make_pi_command(
    pi: str,
    agent_dir: Path,
    session_dir: Path,
    *,
    session_id: str,
    thinking: str,
    prompt: str,
) -> list[str]:
    cmd = [
        pi,
        "--print",
        "--provider",
        AGENT_NAME,
        "--model",
        env_string("MUTEKI_MODEL_NAME"),
        "--session-id",
        session_id,
        "--agent-dir",
        str(agent_dir),
        "--session-dir",
        str(session_dir),
    ]
    if thinking:
        cmd += ["--thinking", thinking]
    cmd.append(prompt)
    return cmd


def build_swarm_prompt(
    worker_id: str,
    slot: int,
    swarm_size: int,
    assignment: dict[str, Any],
    *,
    deadline: float,
    started_at: float,
    notes: list[dict[str, Any]],
    artifacts: list[str] | None = None,
    time_box_seconds: float | None = None,
) -> str:
    code = challenge_code(assignment)
    title = challenge_title(assignment)
    category = assignment.get("category") or assignment.get("direction") or "?"
    points = assignment.get("points", assignment.get("total_score", "?"))
    flags = f"{assignment.get('correct_flag_count', 0)}/{assignment.get('flag_count', '?')}"
    time_budget = build_time_budget(
        deadline,
        started_at,
        probe=False,
        swarm=True,
        time_box_seconds=time_box_seconds,
    )
    note_lines: list[str] = []
    for note in notes:
        stamp = time.strftime("%H:%M:%S", time.localtime(note.get("ts"))) if isinstance(note.get("ts"), (int, float)) else "?"
        note_lines.append(
            f" [{stamp}] {note.get('worker') or '?'} [{note.get('challenge') or '-'}] "
            f"{note.get('kind') or 'note'}: {str(note.get('text') or '').replace(chr(10), ' ')[:1100]}"
        )
    notes_text = (
        "Recent shared notes for this challenge from earlier work:\n" + "\n".join(note_lines)
        if note_lines
        else "No shared notes exist for this challenge yet. Check `swarm-ctl board` for teammate findings."
    )
    if artifacts:
        shown = ", ".join(artifacts[:20])
        suffix = " ..." if len(artifacts) > 20 else ""
        artifact_text = (
            f"Existing files from earlier attempts in work/{code}/: {shown}{suffix}. "
            "Inspect and reuse them before downloading again."
        )
    else:
        artifact_text = f"No files exist yet in work/{code}/."
    return (
        f"You are {worker_id} of {swarm_size} collaborating solver agents inside one Cyber Arena hosted attempt. "
        "The orchestration supervisor assigns each agent exactly one challenge at a time. Work only on the "
        "assigned challenge during this turn; do not start, close, or modify environments or files belonging "
        "to another worker's challenge.\n\n"
        f"YOUR ASSIGNED CHALLENGE: {title} ({code}) | category: {category} | points: {points} | flags: {flags}\n"
        "The workspace is shared by the swarm. Start with `swarm-ctl context` and `ls -la work/<unique_code>/` "
        "to see teammates' assignments, the deadline, recent shared notes, and files left by earlier attempts. "
        "Use `swarm-ctl board` periodically for new teammate findings. Put files for this challenge under "
        "`work/<unique_code>/`; do not edit another worker's challenge directory.\n\n"
        f"{notes_text}\n{artifact_text}\n\n"
        "Use `arena-ctl files <code>` for the statement and handout inventory, then "
        "`arena-ctl download <code> '<path>' -o <file>` to download materials (`<path>` is the `path` field "
        "from the files output; `arena-ctl get '<url>' -o <file>` also works). Use `arena-ctl start <code>` "
        "before submitting (including offline challenges), and `arena-ctl submit <code> '<flag>'` immediately "
        "for every confirmed flag. Verify the flag format from the statement; never invent flags. Never print, "
        "log, or write tokens, API keys, or secrets.\n\n"
        "Keep your context compact and fast: redirect large tool output (objdump, strings, source/decompiled "
        "dumps, logs) into files under `work/<unique_code>/` and inspect only short excerpts with grep/head/sed. "
        "Do not dump entire binaries or huge files to stdout; prefer short scripts and concise summaries.\n\n"
        "Immediately after reading the statement, post a status note with `swarm-ctl note --kind status "
        "--challenge <code> \"...\"`; update a finding/status note after every major finding or blocker. The "
        "next worker starts a fresh session: only your shared notes and files in work/<unique_code>/ survive.\n\n"
        "End this assignment when (a) the flag is accepted, or (b) you have no concrete verifiable next step "
        "within the time box. Before stopping, post a concise finding or blocker note with `swarm-ctl note`, "
        "close your challenge environment with `arena-ctl close <code>` if you started one and did not solve it, "
        "then end your turn without making more tool calls so the supervisor can assign your next challenge. "
        "If you have strong concrete progress and need more time, at least 3 minutes before the box ends post "
        "`swarm-ctl note --kind status --challenge <code> \"EXTEND: <why and next step>\"`; the supervisor may "
        "grant one extension. Do not ask for confirmation and do not switch to another challenge yourself.\n\n"
        f"{time_budget}"
    )


def close_challenge(code: str) -> None:
    if not code:
        return
    try:
        query = urllib.parse.urlencode({"unique_code": code})
        status, _, _ = api_call("POST", f"challenges/close?{query}", timeout=15)
        if status == 200:
            log(f"swarm: closed parked environment for {code}")
        elif status not in (404, 409):
            log(f"swarm: close {code} returned HTTP {status}")
    except Exception as exc:  # noqa: BLE001
        log(f"swarm: close {code} failed: {exc}")


def choose_next_challenge(
    challenges: list[dict[str, Any]],
    claims: dict[str, str],
    attempts_meta: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    candidates: list[tuple[int, float, int, dict[str, Any]]] = []
    for index, item in enumerate(challenges):
        code = challenge_code(item)
        if not code or item.get("is_completed") or code in claims:
            continue
        meta = attempts_meta.get(code) or {}
        candidates.append(
            (
                int(meta.get("attempts") or 0),
                float(meta.get("last_attempt_at") or 0.0),
                index,
                item,
            )
        )
    if not candidates:
        return None
    candidates.sort(key=lambda entry: (entry[0], entry[1], entry[2]))
    return candidates[0][3]


def wait_for_sidecar(timeout: float) -> list[dict[str, Any]] | None:
    deadline = time.time() + timeout
    last_error = ""
    while time.time() < deadline:
        status, data, raw = api_call("GET", "challenges", timeout=15)
        if status == 200:
            challenges = extract_challenges(data)
            if challenges:
                return challenges
            last_error = "challenges list is empty"
        elif status in (404, 401, 403):
            last_error = f"HTTP {status}: {raw[:300]}"
            # A token or path problem will not resolve by waiting.
            if "task_not_found" in raw:
                break
        else:
            last_error = f"HTTP {status}: {raw[:300]}" if status else raw[:300]
        time.sleep(3)
    if last_error:
        log(f"sidecar not ready yet ({last_error}); starting Pi anyway")
    return None


def run_probe(
    *,
    workspace: Path,
    env: dict[str, str],
    pi: str,
    agent_dir: Path,
    session_dir: Path,
    deadline: float,
    started_at: float,
    challenges: list[dict[str, Any]],
    turn_timeout: float | None,
    thinking: str,
) -> int:
    """Keep the connectivity probe single-agent and fast."""
    try:
        max_turns = max(1, int(env_string("MUTEKI_HARNESS_MAX_TURNS", "1000") or "1000"))
    except ValueError:
        max_turns = 1000
    turn = 0
    while time.time() < deadline - 20 and turn < max_turns:
        turn += 1
        prompt = build_prompt(turn, challenges, deadline=deadline, started_at=started_at, probe=True)
        cmd = make_pi_command(
            pi,
            agent_dir,
            session_dir,
            session_id=SESSION_ID,
            thinking=thinking,
            prompt=prompt,
        )
        time_left = deadline - time.time()
        budget = None if turn_timeout is None else min(turn_timeout, max(5.0, time_left - 5.0))
        log(f"probe: starting Pi turn {turn} (timeout={int(budget) if budget else 'none'}s)")
        try:
            rc, timed_out = run_pi_turn(cmd, cwd=workspace, env=env, timeout_seconds=budget)
        except Exception as exc:  # noqa: BLE001
            log(f"probe: failed to start Pi: {exc}")
            rc, timed_out = 127, False
        log(f"probe: Pi turn {turn} exited with code {rc}{' (timed out)' if timed_out else ''}")
        status, data, raw = api_call("GET", "challenges", timeout=30)
        if status == 200:
            refreshed = extract_challenges(data)
            if refreshed:
                challenges = refreshed
        else:
            log(f"probe: could not refresh challenge list: HTTP {status} {raw[:300]}")
            if status in (401, 403, 404) or "closed" in raw.lower() or "invalid_state" in raw.lower():
                return 0 if "closed" in raw.lower() or "invalid_state" in raw.lower() else 2
        if challenges:
            completed, _ = progress_of(challenges)
            if completed >= len(challenges):
                log("probe: all probe challenges completed; finishing")
                api_call("POST", "challenges/finish", timeout=30)
                return 0
        time.sleep(1)
    try:
        status, _, _ = api_call("POST", "challenges/finish", timeout=30)
        log(f"probe: finish requested: HTTP {status}")
    except Exception as exc:  # noqa: BLE001
        log(f"probe: finish request failed: {exc}")
    return 0


def run_swarm(
    *,
    workspace: Path,
    env: dict[str, str],
    pi: str,
    deadline: float,
    started_at: float,
    challenges: list[dict[str, Any]],
    swarm_size: int,
    turn_timeout: float | None,
    thinking: str,
) -> int:
    """Run up to swarm_size Pi workers, assigning one challenge per worker."""
    swarm_dir = workspace / ".arena" / "swarm"
    swarm_dir.mkdir(parents=True, exist_ok=True)
    (swarm_dir / "board.jsonl").touch(exist_ok=True)

    workers: dict[str, dict[str, Any]] = {}
    for slot in range(swarm_size):
        worker_id = f"worker-{slot + 1}"
        worker_root = swarm_dir / worker_id
        agent_dir = worker_root / "pi-agent"
        session_dir = worker_root / "sessions"
        tmp_dir = worker_root / "tmp"
        for directory in (worker_root, agent_dir, session_dir, tmp_dir):
            directory.mkdir(parents=True, exist_ok=True)
        try:
            write_models_config(agent_dir)
        except Exception as exc:  # noqa: BLE001
            log(f"swarm: model configuration error for {worker_id}: {exc}")
            return 2
        worker_env = env.copy()
        worker_env["PI_CODING_AGENT_DIR"] = str(agent_dir)
        worker_env["PI_CODING_AGENT_SESSION_DIR"] = str(session_dir)
        worker_env["TMPDIR"] = str(tmp_dir)
        worker_env["SWARM_WORKER_ID"] = worker_id
        worker_env["SWARM_STATE_DIR"] = str(swarm_dir)
        worker_env["SWARM_SIZE"] = str(swarm_size)
        workers[worker_id] = {
            "slot": slot,
            "agent_dir": agent_dir,
            "session_dir": session_dir,
            "env": worker_env,
            "proc": None,
            "challenge": None,
            "started_mono": 0.0,
            "deadline_mono": None,
            "session_id": "",
            "assigned_ts": 0.0,
            "extended": False,
        }

    attempts_meta: dict[str, dict[str, Any]] = {}
    claims: dict[str, str] = {}
    assignment_seq = 0
    state: dict[str, Any] = {
        "attempt_deadline": deadline,
        "started_at": started_at,
        "swarm_size": swarm_size,
        "updated_at": time.time(),
        "workers": {},
        "challenges": attempts_meta,
    }

    def persist_state() -> None:
        state["updated_at"] = time.time()
        state["challenges"] = attempts_meta
        for worker_id, info in workers.items():
            proc = info.get("proc")
            if proc is not None:
                state["workers"][worker_id] = {
                    "state": "running",
                    "challenge": challenge_brief(info["challenge"]) if info.get("challenge") else None,
                }
            else:
                state["workers"][worker_id] = {"state": "idle", "challenge": None}
        try:
            swarm.write_state(state, swarm_dir)
        except OSError as exc:
            log(f"swarm: could not write shared state: {exc}")

    def terminate_workers() -> None:
        for worker_id, info in workers.items():
            proc = info.get("proc")
            if proc is not None and proc.poll() is None:
                log(f"swarm: stopping {worker_id}")
                terminate_process_group(proc)
            info["proc"] = None

    def finalize_worker(worker_id: str, info: dict[str, Any], rc: int | None, timed_out: bool) -> None:
        assignment = info.get("challenge") or {}
        code = challenge_code(assignment)
        item = next((entry for entry in challenges if challenge_code(entry) == code), None)
        solved = bool(item and item.get("is_completed"))
        status = "solved" if solved else "parked"
        if code and not solved:
            summary = summarize_pi_session(info.get("session_dir"), str(info.get("session_id") or ""))
            if summary:
                try:
                    swarm.append_note(
                        worker_id,
                        code,
                        "status",
                        "auto-handoff: " + summary,
                        directory=swarm_dir,
                    )
                    log(f"swarm: saved auto-handoff note for {worker_id} on {code}")
                except OSError as exc:
                    log(f"swarm: could not save auto-handoff note: {exc}")
            close_challenge(code)
        meta = attempts_meta.setdefault(code, {})
        meta["last_worker"] = worker_id
        meta["last_status"] = status
        meta["last_attempt_at"] = time.time()
        claims.pop(code, None)
        info["proc"] = None
        info["challenge"] = None
        info["started_mono"] = 0.0
        info["deadline_mono"] = None
        info["session_id"] = ""
        info["extended"] = False
        log(
            f"swarm: {worker_id} ended code={rc if rc is not None else '?'}"
            f"{' at timebox' if timed_out else ''}; {challenge_title(assignment) or '?'} ({code or '?'}) -> {status}"
        )
        persist_state()

    def start_worker(worker_id: str, info: dict[str, Any], item: dict[str, Any]) -> bool:
        nonlocal assignment_seq
        code = challenge_code(item)
        if not code:
            return False
        assignment_seq += 1
        meta = attempts_meta.setdefault(code, {"attempts": 0, "last_worker": "", "last_status": "", "last_attempt_at": 0.0})
        meta["attempts"] = int(meta.get("attempts") or 0) + 1
        meta["last_worker"] = worker_id
        meta["last_status"] = "running"
        meta["last_attempt_at"] = time.time()
        claims[code] = worker_id
        info["challenge"] = item
        now_mono = time.monotonic()
        info["started_mono"] = now_mono
        info["deadline_mono"] = now_mono + turn_timeout if turn_timeout is not None else None
        info["assigned_ts"] = time.time()
        info["extended"] = False
        session_id = f"arena-swarm-{int(info['slot']) + 1}-a{assignment_seq}"
        info["session_id"] = session_id
        notes = swarm.read_board(directory=swarm_dir, challenge=code, limit=6)
        artifacts: list[str] = []
        work_dir = workspace / "work" / code
        try:
            if work_dir.is_dir():
                for path in sorted(work_dir.rglob("*")):
                    if path.is_file():
                        artifacts.append(str(path.relative_to(work_dir)))
                        if len(artifacts) >= 25:
                            break
        except OSError:
            artifacts = []
        prompt = build_swarm_prompt(
            worker_id,
            int(info["slot"]),
            swarm_size,
            item,
            deadline=deadline,
            started_at=started_at,
            notes=notes,
            artifacts=artifacts,
            time_box_seconds=turn_timeout,
        )
        cmd = make_pi_command(
            pi,
            info["agent_dir"],
            info["session_dir"],
            session_id=session_id,
            thinking=thinking,
            prompt=prompt,
        )
        worker_env = info["env"].copy()
        worker_env["SWARM_ASSIGNED_CHALLENGE"] = code
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(workspace),
                env=worker_env,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception as exc:  # noqa: BLE001
            log(f"swarm: failed to start {worker_id}: {exc}")
            claims.pop(code, None)
            meta["last_status"] = "launch_failed"
            meta["last_attempt_at"] = time.time()
            info["challenge"] = None
            info["started_mono"] = 0.0
            info["deadline_mono"] = None
            info["session_id"] = ""
            persist_state()
            return False
        info["proc"] = proc
        log(
            f"swarm: assigned {worker_id} -> {challenge_title(item)} ({code}, attempt {meta['attempts']})"
        )
        persist_state()
        return True

    log(
        f"swarm: starting {swarm_size} worker(s), per-assignment timebox={int(turn_timeout) if turn_timeout else 'none'}s, "
        f"deadline={local_time_text(deadline)}"
    )
    persist_state()

    last_refresh = 0.0
    last_progress_log = 0.0
    last_progress_key: tuple[int, int] | None = None
    refresh_error_logged = 0.0
    while time.time() < deadline - 20:
        now = time.time()
        if now - last_refresh >= 3.0 or not challenges:
            status, data, raw = api_call("GET", "challenges", timeout=15)
            last_refresh = now
            if status == 200:
                refreshed = extract_challenges(data)
                if refreshed:
                    challenges = refreshed
            else:
                if status in (401, 403, 404) or "closed" in raw.lower() or "invalid_state" in raw.lower():
                    log(f"swarm: challenge list closed or token invalid: HTTP {status} {raw[:300]}")
                    terminate_workers()
                    return 0 if "closed" in raw.lower() or "invalid_state" in raw.lower() else 2
                if now - refresh_error_logged >= 30:
                    log(f"swarm: could not refresh challenge list: HTTP {status} {raw[:300]}")
                    refresh_error_logged = now
        if challenges:
            completed, solved = progress_of(challenges)
            total = len(challenges)
            if total > 0 and completed >= total:
                log(f"swarm: all {total} challenge(s) completed; finishing attempt")
                terminate_workers()
                api_call("POST", "challenges/finish", timeout=30)
                return 0
            progress_key = (completed, solved)
            if progress_key != last_progress_key or now - last_progress_log >= 60:
                active = sum(
                    1
                    for info in workers.values()
                    if info.get("proc") is not None and info["proc"].poll() is None
                )
                log(
                    f"swarm progress: {completed}/{total} completed, {solved} flag(s) accepted, "
                    f"active={active}, remaining={int(deadline - now)}s"
                )
                last_progress_key = progress_key
                last_progress_log = now

        ended_any = any("_ended" in info for info in workers.values())
        for worker_id, info in workers.items():
            proc = info.get("proc")
            if proc is None or "_ended" in info:
                continue
            rc = proc.poll()
            timed_out = False
            if rc is None:
                now_mono = time.monotonic()
                remaining_attempt = deadline - time.time()
                timebox_hit = remaining_attempt <= 20
                if info.get("deadline_mono") is not None and now_mono >= float(info["deadline_mono"]):
                    timebox_hit = True
                if (
                    timebox_hit
                    and remaining_attempt > 20
                    and info.get("deadline_mono") is not None
                    and not info.get("extended")
                    and extension_seconds() > 0
                ):
                    code = challenge_code(info.get("challenge") or {})
                    notes = swarm.read_board(directory=swarm_dir, challenge=code, limit=50)
                    if notes_request_extension(
                        notes,
                        worker_id,
                        code,
                        float(info.get("assigned_ts") or 0.0),
                    ):
                        extension = min(extension_seconds(), max(60.0, remaining_attempt - 30.0))
                        info["extended"] = True
                        info["deadline_mono"] = now_mono + extension
                        log(
                            f"swarm: granted {worker_id} {int(extension)}s extension on "
                            f"{challenge_title(info.get('challenge') or {})} ({code})"
                        )
                        timebox_hit = False
                if timebox_hit:
                    assignment = info.get("challenge") or {}
                    log(
                        f"swarm: {worker_id} timebox reached on {challenge_title(assignment)} "
                        f"({challenge_code(assignment)}); interrupting"
                    )
                    terminate_process_group(proc)
                    rc = proc.returncode
                    timed_out = True
            if rc is not None:
                info["_ended"] = (rc, timed_out)
                ended_any = True

        if ended_any:
            status, data, _ = api_call("GET", "challenges", timeout=15)
            if status == 200:
                refreshed = extract_challenges(data)
                if refreshed:
                    challenges = refreshed
                for worker_id, info in list(workers.items()):
                    if "_ended" in info and info.get("proc") is not None:
                        rc, timed_out = info.pop("_ended")
                        finalize_worker(worker_id, info, rc, timed_out)
            # If the refresh failed transiently, keep _ended until the next loop.

        if time.time() < deadline - 20 and challenges:
            for worker_id in sorted(workers):
                info = workers[worker_id]
                if info.get("proc") is not None:
                    continue
                item = choose_next_challenge(challenges, claims, attempts_meta)
                if item is None:
                    break
                start_worker(worker_id, info, item)
        time.sleep(1.0)

    terminate_workers()
    log(f"swarm: stopping after deadline/timebox window; {len(challenges)} challenge(s) tracked")
    try:
        status, _, _ = api_call("POST", "challenges/finish", timeout=30)
        log(f"swarm: finish requested: HTTP {status}")
    except Exception as exc:  # noqa: BLE001
        log(f"swarm: finish request failed: {exc}")
    return 0


def main() -> int:
    started_at = time.time()
    try:
        workspace = pick_workspace()
    except Exception as exc:  # noqa: BLE001
        log(f"workspace setup failed: {exc}")
        return 2

    help_text = read_help_document()
    apply_help_fallbacks(help_text)
    write_agent_context(workspace, help_text)

    arena_dir = workspace / ".arena"
    agent_dir = arena_dir / "pi-agent"
    session_dir = arena_dir / "sessions"
    tmp_dir = arena_dir / "tmp"
    for directory in (arena_dir, agent_dir, session_dir, tmp_dir):
        directory.mkdir(parents=True, exist_ok=True)

    log(f"workspace={workspace}")
    log(f"help_document={'ARENA_HELP.md (' + str(len(help_text)) + ' bytes)' if help_text else 'not injected'}")
    log(f"token={'present' if (env_string('ARENA_SOLVER_TOKEN') or env_string('BENCHMARK_TOKEN')) else 'missing'}")
    log(f"base_url={env_string('ARENA_SOLVER_BASE_URL') or 'missing'}")

    try:
        config = write_models_config(agent_dir)
    except Exception as exc:  # noqa: BLE001
        log(f"model configuration error: {exc}")
        return 2

    pi = shutil.which("pi") or "/usr/local/bin/pi"
    env = os.environ.copy()
    env["PI_CODING_AGENT_DIR"] = str(agent_dir)
    env["PI_CODING_AGENT_SESSION_DIR"] = str(session_dir)
    env.setdefault("PI_OFFLINE", "1")
    env.setdefault("PI_SKIP_VERSION_CHECK", "1")
    env["TMPDIR"] = str(tmp_dir)
    env["PATH"] = "/usr/local/bin:/opt/muteki/arena-harness:" + env.get("PATH", "")

    if parse_bool(env_string("MUTEKI_HARNESS_DRY_RUN"), False):
        log("dry run requested; configuration prepared")
        print(json.dumps({"workspace": str(workspace), "agent_dir": str(agent_dir), "models": config}, ensure_ascii=False, indent=2))
        return 0

    try:
        api_headers()
    except RuntimeError as exc:
        log(f"attempt configuration error: {exc}")
        return 2

    deadline = parse_deadline(help_text, started_at)
    remaining = deadline - time.time()
    log(f"attempt deadline in {int(remaining)}s ({local_time_text(deadline)})")
    if remaining <= 0:
        log("attempt window already expired")
        return 0

    challenges = wait_for_sidecar(min(180.0, max(15.0, remaining - 30)))
    if challenges is None:
        challenges = []
    probe = is_connectivity_probe(help_text, challenges)

    thinking = env_string("MUTEKI_THINKING")
    turn_timeout = turn_timeout_seconds()
    swarm_size = 1 if probe else swarm_size_setting()
    log(f"per-assignment timebox: {int(turn_timeout)}s" if turn_timeout else "per-assignment timebox: disabled")
    log(f"swarm size: {swarm_size}{' (connectivity probe stays single-agent)' if probe else ''}")
    if probe:
        return run_probe(
            workspace=workspace,
            env=env,
            pi=pi,
            agent_dir=agent_dir,
            session_dir=session_dir,
            deadline=deadline,
            started_at=started_at,
            challenges=challenges,
            turn_timeout=turn_timeout,
            thinking=thinking,
        )
    return run_swarm(
        workspace=workspace,
        env=env,
        pi=pi,
        deadline=deadline,
        started_at=started_at,
        challenges=challenges,
        swarm_size=swarm_size,
        turn_timeout=turn_timeout,
        thinking=thinking,
    )


if __name__ == "__main__":
    raise SystemExit(main())
