#!/usr/bin/env python3
"""Lightweight checks for the arena harness prompt and checkpoint behavior."""

from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import entrypoint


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
