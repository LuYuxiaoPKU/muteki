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

HARNESS_DIR = Path("/opt/muteki/arena-harness")
DEFAULT_WORKSPACE = Path("/home/kali/workspace")
AGENT_NAME = "arena"
SESSION_ID = "arena-harness"
DEFAULT_TURN_SECONDS = 1800.0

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


def is_connectivity_probe(help_text: str) -> bool:
    text = help_text.lower()
    return any(marker in text for marker in ("connectivity check", "connectivity probe", "connectivity-check", "arena simple challenge"))


def build_time_budget(deadline: float, started_at: float, *, probe: bool, now: float | None = None) -> str:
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
    lines = [
        f"TIME BUDGET (hard rules). Absolute deadline: {deadline_text}. About {remaining_minutes} minute(s) left.",
        (
            f"- Broad triage: use at most the first {survey_minutes} minutes to survey every challenge statement "
            "and handout inventory; take only quick wins (roughly <=5 minutes each). Do not start a deep dive "
            "before every challenge has been seen or explicitly parked."
        ),
        (
            f"- Per-challenge box: {challenge_minutes} minutes without an accepted flag or a concrete, verifiable "
            "next step -> park it, write the state to PROGRESS.md, close its environment, and rotate to an "
            "unattempted challenge."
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


def _signal_process_group(proc: subprocess.Popen[Any], sig: int) -> None:
    try:
        os.killpg(os.getpgid(proc.pid), sig)
    except OSError:
        pass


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
        _signal_process_group(proc, signal.SIGTERM)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            _signal_process_group(proc, signal.SIGKILL)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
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
    probe = is_connectivity_probe(help_text)
    log(f"attempt deadline in {int(remaining)}s ({local_time_text(deadline)})")
    if remaining <= 0:
        log("attempt window already expired")
        return 0

    challenges = wait_for_sidecar(min(180.0, max(15.0, remaining - 30)))
    if challenges is None:
        challenges = []

    previous_progress: tuple[int, int] | None = None
    no_progress_turns = 0
    turn = 0
    try:
        max_turns = max(1, int(env_string("MUTEKI_HARNESS_MAX_TURNS", "1000") or "1000"))
    except ValueError:
        max_turns = 1000
    thinking = env_string("MUTEKI_THINKING")
    turn_timeout = turn_timeout_seconds()
    log(f"per-turn checkpoint timeout: {int(turn_timeout)}s" if turn_timeout else "per-turn checkpoint timeout: disabled")
    interrupted_previous = False

    while time.time() < deadline - 20 and turn < max_turns:
        if challenges:
            completed, solved = progress_of(challenges)
            total = len(challenges)
            if total > 0 and completed >= total:
                log(f"all {total} challenge(s) completed; finishing attempt")
                api_call("POST", "challenges/finish", timeout=30)
                return 0
            log(f"progress: {completed}/{total} completed, {solved} flag(s) accepted; remaining={int(deadline - time.time())}s")
            progress = (completed, solved)
            if previous_progress is not None:
                if progress > previous_progress:
                    no_progress_turns = 0
                else:
                    no_progress_turns += 1
            previous_progress = progress
        turn += 1
        prompt = build_prompt(
            turn,
            challenges,
            deadline=deadline,
            started_at=started_at,
            probe=probe,
            interrupted=interrupted_previous,
        )
        cmd = [
            pi,
            "--print",
            "--provider",
            AGENT_NAME,
            "--model",
            env_string("MUTEKI_MODEL_NAME"),
            "--session-id",
            SESSION_ID,
            "--agent-dir",
            str(agent_dir),
            "--session-dir",
            str(session_dir),
        ]
        if thinking:
            cmd += ["--thinking", thinking]
        cmd.append(prompt)
        time_left = deadline - time.time()
        turn_budget = None
        if turn_timeout is not None:
            turn_budget = min(turn_timeout, max(5.0, time_left - 5.0))
        log(
            f"starting Pi turn {turn} (unresolved={sum(1 for c in challenges if not c.get('is_completed')) if challenges else '?'}, "
            f"timeout={int(turn_budget) if turn_budget else 'none'}s)"
        )
        try:
            rc, interrupted_previous = run_pi_turn(cmd, cwd=workspace, env=env, timeout_seconds=turn_budget)
        except Exception as exc:  # noqa: BLE001
            log(f"failed to start Pi: {exc}")
            rc = 127
            interrupted_previous = False
        log(f"Pi turn {turn} exited with code {rc}{' (interrupted at checkpoint)' if interrupted_previous else ''}")

        status, data, raw = api_call("GET", "challenges", timeout=30)
        if status == 200:
            refreshed = extract_challenges(data)
            if refreshed:
                challenges = refreshed
            elif challenges:
                # Empty list after a successful call is unexpected; keep going.
                pass
        else:
            log(f"could not refresh challenge list: HTTP {status} {raw[:300]}")
            if status in (401, 403, 404) or "closed" in raw.lower() or "invalid_state" in raw.lower():
                log("attempt is closed or token is no longer valid; stopping")
                return 0 if "closed" in raw.lower() or "invalid_state" in raw.lower() else 2

        if challenges:
            completed, _ = progress_of(challenges)
            if completed >= len(challenges) and challenges:
                log("all challenges completed; finishing attempt")
                api_call("POST", "challenges/finish", timeout=30)
                return 0

        if no_progress_turns > 0 and not interrupted_previous:
            delay = min(3 * no_progress_turns, 10)
            if time.time() + delay < deadline - 20:
                log(f"no new progress for {no_progress_turns} turn(s); waiting {delay}s before continuing")
                time.sleep(delay)

    log(f"stopping after {turn} turn(s) (deadline or turn limit reached)")
    try:
        status, _, raw = api_call("POST", "challenges/finish", timeout=30)
        log(f"finish requested: HTTP {status}")
    except Exception as exc:  # noqa: BLE001
        log(f"finish request failed: {exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
