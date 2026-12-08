#!/usr/bin/env python3
"""End-to-end gate: Muteki control plane -> pi.rpc adapter -> the kernel pi.

`smoke.sh` drives `pi` directly and proves the runtime works. This proves the
*integration*: it starts the real server, registers the kernel runtime, opens a
thread whose runtime is `pi.rpc`, sends one turn and waits for the assistant
text. Nothing here is mocked; the child process is `pi-kernel/pi-home/bin/pi`.

Run it after a `git merge upstream/main`, after a Pi version bump, and whenever
a descriptor, pool or transport change lands.

    pi-kernel/compat/e2e.py

Exit codes follow `probe.sh`: 0 pass, 1 the loop is broken, 2 setup is missing
(no server binary, no test-endpoint config, no kernel pi).

Environment:
    MUTEKI_SERVER_BIN  path to the server binary (default .cache/target/debug/muteki-server)
    PI_KERNEL_E2E_KEEP=1  keep the temporary state directory for inspection
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

TOKEN = "MUTEKI_PI_SERVER_OK"
HERE = Path(__file__).resolve().parent
KERNEL = HERE.parent
REPO = KERNEL.parent
CONFIG = KERNEL / ".env.local.json"
DEFAULT_BINARY = REPO / ".cache/target/debug/muteki-server"

# A cold `cargo build` is minutes; the turn itself is seconds. These are the
# budgets for each wait, not for the whole run.
BOOT_SECONDS = 90
TURN_SECONDS = 240


def fail(message: str) -> "NoReturn":  # type: ignore[name-defined]
    print(f"e2e: FAIL — {message}", file=sys.stderr)
    sys.exit(1)


def setup(message: str) -> "NoReturn":  # type: ignore[name-defined]
    print(f"e2e: {message}", file=sys.stderr)
    sys.exit(2)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def call(base: str, method: str, path: str, body: dict | None = None, timeout: float = 60.0):
    data = None if body is None else json.dumps(body).encode()
    headers = {} if data is None else {"content-type": "application/json"}
    request = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            raw = reply.read()
    except urllib.error.HTTPError as error:
        raw = error.read()
        detail = raw.decode("utf-8", "replace")[:400]
        fail(f"{method} {path} -> HTTP {error.code}: {detail}")
    except urllib.error.URLError as error:
        fail(f"{method} {path} -> {error.reason}")
    if not raw:
        return {}
    parsed = json.loads(raw)
    if isinstance(parsed, dict) and parsed.get("error"):
        fail(f"{method} {path} -> {json.dumps(parsed['error'], ensure_ascii=False)[:400]}")
    return parsed


def wait_http(base: str, seconds: int) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(base + "/api/health", timeout=2) as reply:
                if reply.status == 200:
                    return
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(0.4)
    fail("the server did not answer /api/health")


def wait_ready(base: str, seconds: int) -> dict:
    """Wait until the control plane answers API calls, not just /api/health.

    A fresh state directory boots a service that answers health before it has
    activated; API routes answer 503 `service.not_ready` until it has.
    """
    deadline = time.time() + seconds
    last = ""
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(base + "/api/agent-runtimes/descriptors", timeout=5) as reply:
                if reply.status == 200:
                    return json.loads(reply.read())
        except urllib.error.HTTPError as error:
            last = f"HTTP {error.code}"
        except (urllib.error.URLError, OSError) as error:
            last = str(error)
        time.sleep(0.5)
    fail(f"the API never became ready ({last})")
    return {}


def messages(base: str, thread: str) -> list[dict]:
    body = call(base, "GET", f"/api/threads/{thread}/messages")
    return body.get("messages") or body.get("items") or []


def assistant_text(rows: list[dict]) -> str:
    return "\n".join(
        row.get("text") or "" for row in rows if row.get("role") == "assistant"
    )


def wait_turn(base: str, thread: str) -> list[dict]:
    deadline = time.time() + TURN_SECONDS
    while time.time() < deadline:
        rows = messages(base, thread)
        if TOKEN in assistant_text(rows):
            return rows
        if any(row.get("role") == "assistant" for row in rows):
            # Answer arrived without the token: no point waiting for more.
            return rows
        time.sleep(2)
    fail(f"no assistant message within {TURN_SECONDS}s")
    return []


def main() -> None:
    binary = Path(os.environ.get("MUTEKI_SERVER_BIN") or DEFAULT_BINARY)
    if not binary.is_file():
        setup(
            "no server binary; build one first:\n"
            "  RUSTC_WRAPPER= cargo build -p muteki-server --bin muteki-server"
        )
    if not CONFIG.is_file():
        setup(f"missing {CONFIG} (local test endpoint config)")
    if not (KERNEL / "pi-home/bin/pi").is_file():
        setup("no kernel pi; run pi-kernel/scripts/pi-sync.sh")

    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    provider = config["provider"]
    model = config["model"]

    work = Path(tempfile.mkdtemp(prefix="muteki-pi-e2e-"))
    state = work / "state"
    workspace = work / "ws"
    workspace.mkdir()
    log = (work / "server.log").open("w")
    base = f"http://127.0.0.1:{free_port()}"
    server = subprocess.Popen(
        [str(binary), "--state-dir", str(state), "--port", base.rsplit(":", 1)[1]],
        cwd=str(REPO),
        stdout=log,
        stderr=subprocess.STDOUT,
    )

    try:
        wait_http(base, BOOT_SECONDS)
        print(f"e2e: server     = {binary} on {base}")

        published = wait_ready(base, BOOT_SECONDS)
        engines = sorted(
            row["identity"]["engine"] for row in published.get("descriptors", [])
        )
        if engines != ["pi"]:
            fail(f"descriptors publish {engines}, expected ['pi']")
        print("e2e: engines    = pi")

        # The credential the adapter will resolve: one custom OpenAI-compatible
        # endpoint points pi at the test model.
        call(
            base,
            "PUT",
            "/api/settings/credential-accounts/e2e",
            {
                "engine": "api",
                "worker_engine": "pi",
                "target_engine": "pi",
                "connection": "custom_endpoint",
                "provider": provider,
                "base_url": config["base_url"],
                "target_model": model,
                "models": [model],
                "secret": config["api_key"],
            },
        )

        call(
            base,
            "POST",
            "/api/agent-runtimes",
            {"adapter_id": "pi.rpc", "instance_id": "default", "enabled": True},
        )
        probed = call(
            base,
            "POST",
            "/api/agent-runtimes/pi.rpc:default/probe",
            timeout=180,
        )["instance"]["health"]
        if probed.get("binary_source") != "kernel":
            fail(
                "the runtime did not resolve the kernel pi: "
                f"{probed.get('binary_source')!r} at {probed.get('binary_path')!r}"
            )
        print(f"e2e: runtime    = kernel pi {probed.get('runtime_version')}")

        project = call(
            base,
            "POST",
            "/api/projects",
            {"name": "pi-kernel e2e", "root_path": str(workspace)},
        )["receipt"]["output"]

        thread = call(
            base,
            "POST",
            "/api/threads",
            {
                "command_id": "e2e-thread",
                "title": "pi-kernel e2e",
                "workspace_id": project["workspace_id"],
                "runtime": {
                    "adapter_id": "pi.rpc",
                    "instance_id": "default",
                    "credential_id": "account:e2e",
                    "model": model,
                },
            },
        )["receipt"]["aggregate"]["id"]

        call(
            base,
            "POST",
            f"/api/threads/{thread}/commands",
            {
                "command_type": "conversation.turn.send",
                "command_id": "e2e-turn",
                "payload": {"text": f"Reply with exactly this token and nothing else: {TOKEN}"},
            },
        )

        rows = wait_turn(base, thread)
        answer = assistant_text(rows)
        if TOKEN not in answer:
            fail(f"the model answered without the token: {answer[:300]!r}")
        print(f"e2e: turn       = {answer.strip().splitlines()[0][:120]}")
        print("e2e: PASS — Muteki drove the kernel pi through the pi.rpc adapter")
    finally:
        server.terminate()
        try:
            server.wait(timeout=15)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
        log.close()
        if os.environ.get("PI_KERNEL_E2E_KEEP") == "1":
            print(f"e2e: kept {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
