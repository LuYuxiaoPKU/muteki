#!/usr/bin/env python3
"""Run one real turn through `pi --mode rpc` — the transport the adapter uses.

`pi --mode rpc` is a *persistent* child: closing stdin cancels the turn, so a
naive `printf | pi` proves nothing. This driver keeps stdin open and reads the
event stream until `agent_settled`.

Usage: rpc_turn.py <pi binary> <pi home> <cwd> <provider> <model> <prompt>
Prints the assistant text on stdout. Exit 1 if no text arrived in time.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time

TIMEOUT = 180.0
FLAGS = [
    "--mode",
    "rpc",
    "--no-extensions",
    "--no-mcp",
    "--no-skills",
    "--no-prompt-templates",
    "--no-themes",
    "--no-context-files",
]


def text_of(message: dict) -> str:
    content = message.get("content")
    parts: list[str] = []
    if isinstance(content, str):
        parts.append(content)
    elif isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text") or "")
    return "".join(parts)


def main() -> int:
    pi, home, cwd, provider, model, prompt = sys.argv[1:7]
    import os

    env = dict(os.environ)
    env["PI_CODING_AGENT_DIR"] = home

    proc = subprocess.Popen(
        [pi, *FLAGS],
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    assert proc.stdin is not None and proc.stdout is not None

    def send(record: dict) -> None:
        proc.stdin.write(json.dumps(record) + "\n")
        proc.stdin.flush()

    send({"id": "smoke-model", "type": "set_model", "provider": provider, "modelId": model})
    send({"id": "smoke-prompt", "type": "prompt", "message": prompt})

    collected: list[str] = []
    final = ""
    settled = False
    deadline = time.time() + TIMEOUT
    while time.time() < deadline:
        line = proc.stdout.readline()
        if not line:
            break
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = message.get("type")
        if kind == "message_update":
            delta = message.get("delta") or message.get("data") or {}
            piece = delta.get("text")
            if piece:
                collected.append(piece)
        elif kind == "message_end":
            body = message.get("message") or {}
            if body.get("role") == "assistant":
                whole = text_of(body)
                if whole:
                    final = whole
        elif kind == "agent_settled":
            settled = True
            break

    try:
        proc.stdin.close()
    except Exception:  # noqa: BLE001
        pass
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    if not settled:
        stderr = ""
        if proc.stderr is not None:
            stderr = proc.stderr.read()[-1500:]
        if stderr.strip():
            sys.stderr.write("rpc_turn: " + stderr + "\n")

    # The final assistant message is authoritative; deltas are the fallback for
    # a Pi build that reports the turn without repeating the text.
    text = final or "".join(collected)
    print(text)
    return 0 if text.strip() else 1


if __name__ == "__main__":
    sys.exit(main())
