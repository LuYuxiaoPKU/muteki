#!/usr/bin/env python3
"""Lightweight checks for the arena harness prompt and checkpoint behavior."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import arena_ctl
import entrypoint
import swarm_ctl


CHALLENGES = [
    {
        "unique_code": "ch-a",
        "title": "Example reverse",
        "category": "逆向工程",
        "points": 1000,
        "flag_count": 1,
        "correct_flag_count": 0,
        "is_completed": False,
    },
    {
        "unique_code": "ch-b",
        "title": "Example web",
        "category": "渗透测试",
        "points": 1200,
        "flag_count": 1,
        "correct_flag_count": 1,
        "is_completed": True,
    },
]


class PromptTests(unittest.TestCase):
    def test_first_prompt_has_deadline_triage_and_rotation(self) -> None:
        now = time.time()
        started = now - 600
        deadline = now + 4 * 3600
        prompt = entrypoint.build_prompt(1, CHALLENGES, deadline=deadline, started_at=started)
        self.assertIn("Absolute deadline:", prompt)
        self.assertIn("Broad triage:", prompt)
        self.assertIn("Per-challenge box:", prompt)
        self.assertIn("Do not prefer offline challenges", prompt)
        self.assertIn("Example reverse", prompt)
        self.assertIn("Final ", prompt)
        self.assertIn("minutes: no new deep dives", prompt)
        self.assertNotIn("Example web", prompt)

    def test_checkpoint_prompt_marks_interruption(self) -> None:
        now = time.time()
        prompt = entrypoint.build_prompt(
            2,
            CHALLENGES,
            deadline=now + 3 * 3600,
            started_at=now - 1800,
            interrupted=True,
        )
        self.assertIn("previous turn may have been interrupted", prompt)
        self.assertIn("PROGRESS.md", prompt)
        self.assertIn("Per-challenge box:", prompt)

    def test_final_phase_is_explicit(self) -> None:
        now = time.time()
        text = entrypoint.build_time_budget(now + 60, now - 5 * 3600, probe=False, now=now)
        self.assertIn("FINAL PHASE NOW", text)
        self.assertIn("submit anything ready immediately", text)

    def test_probe_prompt_skips_start_close(self) -> None:
        now = time.time()
        prompt = entrypoint.build_prompt(1, CHALLENGES, deadline=now + 3600, started_at=now, probe=True)
        self.assertIn("connectivity probe", prompt)
        self.assertIn("do not call start or close", prompt)
        self.assertNotIn("Broad triage:", prompt)

    def test_probe_detected_from_challenge_title_or_help(self) -> None:
        probe_challenges = [{"unique_code": "probe-1", "title": "Arena Simple Challenge 01"}]
        self.assertTrue(entrypoint.is_connectivity_probe("generic platform help", probe_challenges))
        self.assertTrue(entrypoint.is_connectivity_probe("This is a connectivity check", CHALLENGES))
        self.assertFalse(entrypoint.is_connectivity_probe("generic platform help", CHALLENGES))

    def test_swarm_time_budget_has_no_broad_triage_and_has_extension(self) -> None:
        now = time.time()
        budget = entrypoint.build_time_budget(
            now + 4 * 3600,
            now - 300,
            probe=False,
            swarm=True,
            time_box_seconds=1800,
        )
        self.assertNotIn("Broad triage:", budget)
        self.assertIn("ONE assigned challenge", budget)
        self.assertIn("Assignment box: about 30 minutes", budget)
        self.assertIn("EXTEND:", budget)
        self.assertIn("swarm-ctl note", budget)


class SwarmTests(unittest.TestCase):
    def test_swarm_size_defaults_to_three_and_clamps(self) -> None:
        self.assertEqual(entrypoint.swarm_size_setting(), 3)
        with mock.patch.dict(os.environ, {"MUTEKI_SWARM_SIZE": "5"}):
            self.assertEqual(entrypoint.swarm_size_setting(), 5)
        with mock.patch.dict(os.environ, {"MUTEKI_SWARM_SIZE": "0"}):
            self.assertEqual(entrypoint.swarm_size_setting(), 1)
        with mock.patch.dict(os.environ, {"MUTEKI_SWARM_SIZE": "99"}):
            self.assertEqual(entrypoint.swarm_size_setting(), entrypoint.MAX_SWARM_SIZE)

    def test_choose_next_prefers_unattempted_and_skips_claims(self) -> None:
        challenges = [
            {"unique_code": "a", "title": "A", "is_completed": False},
            {"unique_code": "b", "title": "B", "is_completed": False},
            {"unique_code": "c", "title": "C", "is_completed": True},
            {"unique_code": "d", "title": "D", "is_completed": False},
        ]
        attempts = {"a": {"attempts": 2, "last_attempt_at": 1.0}, "b": {"attempts": 1, "last_attempt_at": 2.0}}
        chosen = entrypoint.choose_next_challenge(challenges, {"b": "worker-1"}, attempts)
        self.assertIsNotNone(chosen)
        self.assertEqual(entrypoint.challenge_code(chosen), "d")
        chosen2 = entrypoint.choose_next_challenge(challenges, {"b": "worker-1", "d": "worker-2"}, attempts)
        self.assertEqual(entrypoint.challenge_code(chosen2), "a")

    def test_swarm_ctl_context_and_note(self) -> None:
        with tempfile.TemporaryDirectory(prefix="swarm-ctl-test-") as tmp:
            state_dir = Path(tmp)
            swarm_ctl.write_state(
                {
                    "attempt_deadline": time.time() + 3600,
                    "swarm_size": 3,
                    "workers": {
                        "worker-1": {"state": "running", "challenge": {"unique_code": "a", "title": "Alpha"}},
                        "worker-2": {"state": "running", "challenge": {"unique_code": "b", "title": "Beta"}},
                        "worker-3": {"state": "idle", "challenge": None},
                    },
                },
                state_dir,
            )
            env = {
                "SWARM_STATE_DIR": str(state_dir),
                "SWARM_WORKER_ID": "worker-1",
                "SWARM_ASSIGNED_CHALLENGE": "a",
            }
            with mock.patch.dict(os.environ, env, clear=False):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    rc = swarm_ctl.main(["note", "--kind", "finding", "alpha hint"])
                self.assertEqual(rc, 0)
                self.assertIn("recorded [finding]", out.getvalue())
                notes = swarm_ctl.read_board(directory=state_dir, challenge="a", limit=5)
                self.assertEqual(len(notes), 1)
                self.assertEqual(notes[0]["text"], "alpha hint")
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    rc = swarm_ctl.main(["context"])
                self.assertEqual(rc, 0)
                text = out.getvalue()
                self.assertIn("Worker: worker-1; assigned challenge: a", text)
                self.assertIn("worker-2: running b Beta", text)
                self.assertIn("alpha hint", text)

    def test_swarm_prompt_assigns_one_challenge_and_blackboard(self) -> None:
        now = time.time()
        prompt = entrypoint.build_swarm_prompt(
            "worker-2",
            1,
            3,
            CHALLENGES[0],
            deadline=now + 4 * 3600,
            started_at=now - 300,
            notes=[{"ts": now, "worker": "worker-1", "challenge": "ch-a", "kind": "finding", "text": "partial clue"}],
            artifacts=["handouts/a.zip", "notes.txt"],
            time_box_seconds=1800,
        )
        self.assertIn("worker-2 of 3", prompt)
        self.assertIn("Example reverse (ch-a)", prompt)
        self.assertIn("swarm-ctl context", prompt)
        self.assertIn("partial clue", prompt)
        self.assertIn("do not switch to another challenge yourself", prompt)
        self.assertIn("arena-ctl download <code> '<path>' -o <file>", prompt)
        self.assertIn("Existing files from earlier attempts in work/ch-a/", prompt)
        self.assertIn("handouts/a.zip", prompt)
        self.assertIn("Keep your context compact", prompt)
        self.assertIn("EXTEND:", prompt)
        self.assertNotIn("Broad triage:", prompt)

    def test_extension_notes_require_worker_challenge_prefix_and_freshness(self) -> None:
        now = time.time()
        notes = [
            {"ts": now - 100, "worker": "worker-1", "challenge": "ch-a", "kind": "status", "text": "EXTEND: need 10m"},
        ]
        self.assertTrue(entrypoint.notes_request_extension(notes, "worker-1", "ch-a", now - 200))
        self.assertFalse(entrypoint.notes_request_extension(notes, "worker-2", "ch-a", now - 200))
        self.assertFalse(entrypoint.notes_request_extension(notes, "worker-1", "ch-b", now - 200))
        self.assertFalse(entrypoint.notes_request_extension(notes, "worker-1", "ch-a", now - 50))
        notes[0]["text"] = "still working"
        self.assertFalse(entrypoint.notes_request_extension(notes, "worker-1", "ch-a", now - 200))

    def test_summarize_pi_session_extracts_last_text_and_command(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sessions = Path(td) / "proj"
            sessions.mkdir()
            path = sessions / "2026-12-15T12-00-00-000Z_arena-swarm-1-a1.jsonl"
            records = [
                {"type": "message", "message": {"role": "assistant", "content": [{"type": "text", "text": "old summary"}]}},
                {
                    "type": "message",
                    "message": {
                        "role": "assistant",
                        "content": [
                            {"type": "thinking", "thinking": "hidden"},
                            {"type": "text", "text": "Found admin token; next exploit the upload. flag{TOPSECRET}"},
                            {"type": "toolCall", "name": "bash", "arguments": {"command": "arena-ctl download ch-a handouts/a.zip -o a.zip"}},
                        ],
                    },
                },
            ]
            path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
            summary = entrypoint.summarize_pi_session(Path(td), "arena-swarm-1-a1")
            self.assertIn("Found admin token", summary)
            self.assertIn("arena-ctl download ch-a", summary)
            self.assertNotIn("TOPSECRET", summary)

    def test_timebox_defaults_and_extension_env(self) -> None:
        self.assertEqual(entrypoint.DEFAULT_TURN_SECONDS, 1800.0)
        with mock.patch.dict(os.environ, {"MUTEKI_HARNESS_TURN_SECONDS": "", "MUTEKI_HARNESS_EXTENSION_SECONDS": ""}):
            self.assertEqual(entrypoint.turn_timeout_seconds(), 1800.0)
            self.assertEqual(entrypoint.extension_seconds(), 900.0)
        with mock.patch.dict(os.environ, {"MUTEKI_HARNESS_TURN_SECONDS": "60", "MUTEKI_HARNESS_EXTENSION_SECONDS": "0"}):
            self.assertEqual(entrypoint.turn_timeout_seconds(), 60.0)
            self.assertEqual(entrypoint.extension_seconds(), 0.0)


class ArenaCtlTests(unittest.TestCase):
    def setUp(self) -> None:
        self.paths: list[str] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                pass

            def do_GET(self) -> None:
                outer.paths.append(self.path)
                body = b"handout-bytes"
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def test_download_and_get_bare_path_resolve_challenge_file_url(self) -> None:
        env = {
            "ARENA_SOLVER_BASE_URL": f"http://127.0.0.1:{self.port}",
            "ARENA_SOLVER_TOKEN": "test-token",
            "SWARM_ASSIGNED_CHALLENGE": "ch-env",
        }
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, env, clear=False):
            out1 = Path(td) / "a.bin"
            out2 = Path(td) / "b.bin"
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(arena_ctl.main(["download", "ch-1", "handouts/a.zip", "-o", str(out1)]), 0)
                self.assertEqual(arena_ctl.main(["get", "handouts/b.txt", "-o", str(out2)]), 0)
            self.assertEqual(out1.read_bytes(), b"handout-bytes")
            self.assertEqual(out2.read_bytes(), b"handout-bytes")
        self.assertEqual(len(self.paths), 2)
        first = urllib.parse.urlparse(self.paths[0])
        second = urllib.parse.urlparse(self.paths[1])
        self.assertEqual(first.path, "/openapi/v1/challenges/files")
        self.assertEqual(urllib.parse.parse_qs(first.query), {"unique_code": ["ch-1"], "path": ["handouts/a.zip"]})
        self.assertEqual(second.path, "/openapi/v1/challenges/files")
        self.assertEqual(urllib.parse.parse_qs(second.query), {"unique_code": ["ch-env"], "path": ["handouts/b.txt"]})


class TimeoutTests(unittest.TestCase):
    def test_run_pi_turn_kills_a_long_child(self) -> None:
        started = time.monotonic()
        rc, timed_out = entrypoint.run_pi_turn(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            cwd=Path("."),
            env={},
            timeout_seconds=0.5,
        )
        elapsed = time.monotonic() - started
        self.assertTrue(timed_out)
        self.assertNotEqual(rc, 0)
        self.assertLess(elapsed, 5.0)


if __name__ == "__main__":
    unittest.main()
