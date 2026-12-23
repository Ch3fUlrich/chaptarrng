#!/usr/bin/env python3
"""Regression tests for the BookshelfNG predecessor startup health window."""

from __future__ import annotations

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import unittest


SCRIPT = Path(__file__).with_name("test-bookshelf-standalone-handoff.py")
SPEC = spec_from_file_location("bookshelf_standalone_handoff", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
HANDOFF = module_from_spec(SPEC)
SPEC.loader.exec_module(HANDOFF)


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class FakeProcess:
    def __init__(self, clock: FakeClock, exit_at: float | None = None) -> None:
        self.clock = clock
        self.exit_at = exit_at

    def poll(self) -> int | None:
        if self.exit_at is not None and self.clock.monotonic() >= self.exit_at:
            return 1
        return None


class StandaloneHandoffHealthTests(unittest.TestCase):
    def run_settle(self, healthy, process=None) -> None:
        clock = FakeClock()
        HANDOFF.wait_for_predecessor_startup_settle(
            process or FakeProcess(clock),
            health_probe=lambda: healthy(clock.monotonic()),
            settle_seconds=2,
            health_gap_grace_seconds=0.75,
            poll_interval_seconds=0.25,
            monotonic=clock.monotonic,
            sleep=clock.sleep,
        )

    def test_brief_health_probe_gap_can_recover_during_settle_window(self) -> None:
        self.run_settle(lambda now: not 0.5 <= now < 1.25)

    def test_sustained_health_gap_still_fails_closed(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "lost /ping"):
            self.run_settle(lambda now: now < 0.5)

    def test_predecessor_exit_still_fails_closed(self) -> None:
        clock = FakeClock()
        process = FakeProcess(clock, exit_at=0.75)
        with self.assertRaisesRegex(RuntimeError, "exited during"):
            HANDOFF.wait_for_predecessor_startup_settle(
                process,
                health_probe=lambda: True,
                settle_seconds=2,
                health_gap_grace_seconds=0.75,
                poll_interval_seconds=0.25,
                monotonic=clock.monotonic,
                sleep=clock.sleep,
            )


if __name__ == "__main__":
    unittest.main()
