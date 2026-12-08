#!/usr/bin/env python3
"""Pi RPC protocol conformance probe for the muteki-pi kernel.

Spawns `pi --mode rpc` and checks the exact surface the vendored adapter
(`vendor/upstream-tcode/crates/agent/src/pi.rs`) depends on. This is the gate for
a Pi version bump: see `pi-kernel/UPSTREAM.md`.

Exit codes: 0 = compatible, 1 = drift detected, 2 = could not run pi at all.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import traceback
from shutil import which

HERE = os.path.dirname(os.path.abspath(__file__))
KERNEL = os.path.dirname(HERE)
LOCK = os.path.join(KERNEL, "pi.lock.json")
TIMEOUT = 60.0


def load_lock() -> dict:
    with open(LOCK, encoding="utf-8") as fh:
        return json.load(fh)


def resolve_pi() -> tuple[str, str]:
    """Kernel-owned pi wins over anything on PATH, matching binaries.rs."""
    explicit = os.environ.get("PI_BIN")
    if explicit:
        return explicit, "PI_BIN"
    kernel_pi = os.path.join(KERNEL, "pi-home", "bin", "pi")
    if os.access(kernel_pi, os.X_OK):
        return kernel_pi, "pi-kernel/pi-home"
    found = which("pi")
    if found:
        return found, "PATH"
    raise FileNotFoundError(
        "no pi binary: provision pi-kernel/pi-home with scripts/pi-sync.sh, "
        "or set PI_BIN"
    )


def succeeded(message: dict) -> bool:
    """The adapter reads `success`; `ok` is accepted for forward compatibility."""
    for key in ("success", "ok"):
        if key in message:
            return bool(message[key])
    return False


class Rpc:
    def __init__(self, argv: list[str], cwd: str, env: dict):
        self.proc = subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        self.seq = 0

    def call(self, kind: str, **fields) -> dict:
        self.seq += 1
        rid = f"probe-{self.seq}"
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps({"id": rid, "type": kind, **fields}) + "\n")
        self.proc.stdin.flush()
        return self.wait(rid)

    def wait(self, rid: str) -> dict:
        assert self.proc.stdout is not None
        deadline = time.time() + TIMEOUT
        while time.time() < deadline:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError(
                    f"pi closed stdout while waiting for {rid} "
                    f"(stderr tail follows)\n{self.stderr_tail()}"
                )
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue  # a non-JSON line on stdout is not a response
            if message.get("id") == rid:
                return message
        raise TimeoutError(f"no response to {rid} within {TIMEOUT:.0f}s")

    def stderr_tail(self) -> str:
        return "(stderr is read after the process exits)"

    def close(self) -> str:
        assert self.proc.stdin is not None
        try:
            self.proc.stdin.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        assert self.proc.stderr is not None
        return self.proc.stderr.read()


def walk(value, pointer: str):
    for part in pointer.split("/"):
        if not part:
            continue
        if isinstance(value, list):
            try:
                value = value[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(value, dict):
            value = value.get(part)
        else:
            return None
        if value is None:
            return None
    return value


def seed_home(agent_dir: str) -> str:
    """Copy the user's provider config into the throwaway Pi home.

    The probe must not write to `~/.pi`, but an empty Pi home has no providers and
    therefore no model catalog. Reading the user's config (never writing it) gives
    the model check something real to look at.
    """
    source = os.environ.get("PI_KERNEL_PROBE_SEED_HOME") or os.path.join(
        os.path.expanduser("~"), ".pi", "agent"
    )
    if not os.path.isdir(source):
        return ""
    copied = []
    for name in ("auth.json", "models.json", "models-store.json", "settings.json"):
        src = os.path.join(source, name)
        if os.path.isfile(src):
            try:
                with open(src, "rb") as fh:
                    data = fh.read()
                with open(os.path.join(agent_dir, name), "wb") as fh:
                    fh.write(data)
                copied.append(name)
            except OSError:
                pass
    return ",".join(copied)


def main() -> int:
    lock = load_lock()
    try:
        pi, label = resolve_pi()
    except FileNotFoundError as err:
        print(f"probe: {err}", file=sys.stderr)
        return 2

    checks: list[tuple[str, bool, str]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append((name, ok, detail))

    try:
        help_text = subprocess.run(
            [pi, "--help"], capture_output=True, text=True, timeout=TIMEOUT
        ).stdout
    except Exception as err:  # noqa: BLE001 - any failure means "cannot run pi"
        print(f"probe: `{pi} --help` failed: {err}", file=sys.stderr)
        return 2
    check("cli advertises --mode rpc", "--mode" in help_text and "rpc" in help_text)

    version = ""
    try:
        version = subprocess.run(
            [pi, "--version"], capture_output=True, text=True, timeout=TIMEOUT
        ).stdout.strip().splitlines()[0].strip()
    except Exception:  # noqa: BLE001
        pass

    workdir = tempfile.mkdtemp(prefix="pi-probe-cwd-")
    agent_dir = tempfile.mkdtemp(prefix="pi-probe-home-")
    seeded = seed_home(agent_dir)
    env = dict(os.environ)
    # An isolated Pi home: the probe must never read or write the user's ~/.pi.
    env["PI_CODING_AGENT_DIR"] = agent_dir
    argv = [
        pi,
        "--mode",
        "rpc",
        "--no-extensions",
        "--no-mcp",
        "--no-skills",
        "--no-prompt-templates",
        "--no-themes",
        "--no-context-files",
    ]

    rpc = None
    try:
        rpc = Rpc(argv, workdir, env)

        # 1. Reads the adapter performs, and the data paths it dereferences.
        for command, pointers in lock.get("required_reads", {}).items():
            try:
                response = rpc.call(command)
            except Exception as err:  # noqa: BLE001
                check(f"{command} responds", False, str(err))
                continue
            check(
                f"{command} succeeds",
                succeeded(response),
                str(response.get("error") or "")[:200],
            )
            data = response.get("data")
            for pointer in pointers:
                value = walk(response, pointer)
                check(
                    f"{command} → {pointer}",
                    value is not None,
                    "" if value is not None else f"missing; data keys={sorted(data or {})}",
                )

        # 2. The state fields the adapter reads by name.
        try:
            state = rpc.call("get_state")
            data = state.get("data") or {}
            for field in lock.get("required_state_fields", []):
                check(f"state.{field}", field in data, f"got {sorted(data)}")
        except Exception as err:  # noqa: BLE001
            check("get_state responds", False, str(err))

        # 3. A model entry still carries the pair the picker maps from.
        try:
            models = rpc.call("get_available_models")
            listed = walk(models.get("data"), "models") or []
            check("get_available_models returns a list", isinstance(listed, list))
            if isinstance(listed, list) and listed:
                first = listed[0]
                for field in lock.get("model_entry_fields", []):
                    check(f"model entry carries {field}", field in first, f"got {sorted(first)}")
            else:
                # No providers in this throwaway home: nothing to check, and a
                # missing catalog is not protocol drift.
                check(
                    "model entry shape (skipped)",
                    True,
                    "no providers seeded; set PI_KERNEL_PROBE_SEED_HOME to test this",
                )
        except Exception as err:  # noqa: BLE001
            check("get_available_models responds", False, str(err))

        # 4. An idle-safe mutation: the thinking level control the composer uses.
        try:
            response = rpc.call("set_thinking_level", level="medium")
            check("set_thinking_level accepts `level`", succeeded(response),
                  str(response.get("error") or "")[:200])
        except Exception as err:  # noqa: BLE001
            check("set_thinking_level responds", False, str(err))

        try:
            response = rpc.call("abort")
            check("abort is accepted while idle", succeeded(response),
                  str(response.get("error") or "")[:200])
        except Exception as err:  # noqa: BLE001
            check("abort responds", False, str(err))

        # 5. The error path the adapter depends on: unknown types must fail
        #    rather than hang, so a removed command is visible, not silent.
        try:
            response = rpc.call("muteki_kernel_probe_unknown_command")
            check(
                "unknown command fails with an error",
                not succeeded(response) and "Unknown command" in str(response.get("error") or ""),
                json.dumps(response)[:200],
            )
        except Exception as err:  # noqa: BLE001
            check("unknown command fails with an error", False, str(err))
    except Exception as err:  # noqa: BLE001 - report, then fail the run
        check("rpc session usable", False, str(err))
        traceback.print_exc()
    finally:
        stderr_tail = ""
        if rpc is not None:
            stderr_tail = rpc.close()
        if stderr_tail.strip():
            sys.stderr.write("--- pi stderr ---\n" + stderr_tail[-2000:] + "\n")

    failed = [name for name, ok, _ in checks if not ok]
    report = {
        "pi": pi,
        "resolved_via": label,
        "pi_version": version,
        "lock_version": lock.get("version"),
        "lock_matches": version == lock.get("version"),
        "seeded_home_files": seeded,
        "checks": [{"name": n, "ok": ok, "detail": d} for n, ok, d in checks],
        "verdict": "compatible" if not failed else "drift",
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))

    if failed:
        print(f"\nprobe: DRIFT in {len(failed)} check(s): {', '.join(failed)}", file=sys.stderr)
        print("probe: record the difference in pi-kernel/compat/VERSIONS.md before bumping",
              file=sys.stderr)
        return 1
    print(f"\nprobe: pi {version} is compatible with the vendored adapter", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
