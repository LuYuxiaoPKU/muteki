#!/usr/bin/env python3
"""Lightweight checks for the arena harness prompt and checkpoint behavior."""

from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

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
        )
        self.assertIn("worker-2 of 3", prompt)
        self.assertIn("Example reverse (ch-a)", prompt)
        self.assertIn("swarm-ctl context", prompt)
        self.assertIn("partial clue", prompt)
        self.assertIn("do not switch to another challenge yourself", prompt)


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
