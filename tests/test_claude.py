import json
import os
import subprocess
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from unittest import mock

from usbscreen import claude

NOW = datetime(2026, 12, 21, 16, 25)
REPLY = """You are currently using your subscription to power your Claude Code usage

Current session: 12% used · 2h 25m of 5h · resets Dec 21, 7pm (America/Chicago)
Current week (all models): 15% used · day 5 of 7 · resets Dec 23, 6pm (America/Chicago)

What's contributing to your usage?
  89%  Check which models your subagents use
"""


def fetch(**reply):
    output = json.dumps({"num_turns": 0, "is_error": False, "result": REPLY, **reply})
    done = subprocess.CompletedProcess([], 0, output, "")
    with mock.patch.object(claude.shutil, "which", return_value="claude"):
        with mock.patch.object(claude.subprocess, "run", return_value=done):
            return claude.fetch_usage()


class ClaudeTest(unittest.TestCase):
    def test_parses_real_reply(self):
        self.assertEqual(
            claude.parse_usage(REPLY, NOW),
            [
                claude.Limit("Session", 12, datetime(2026, 12, 21, 19), timedelta(hours=5)),
                claude.Limit("Week", 15, datetime(2026, 12, 23, 18), timedelta(days=7)),
            ],
        )

    def test_reset_time_formats(self):
        cases = {
            "resets Jan 2, 12am": datetime(2027, 1, 2, 0),
            "resets Dec 21 at 7:30pm": datetime(2026, 12, 21, 19, 30),
            "resets 12pm": datetime(2026, 12, 22, 12),
            "resets 5:05pm": datetime(2026, 12, 21, 17, 5),
            "resets Feb 31, 1pm": None,
            "": None,
        }
        for text, expected in cases.items():
            self.assertEqual(claude.parse_reset(text, NOW), expected, text)

    def test_countdown(self):
        self.assertEqual(claude.reset_text(datetime(2026, 12, 21, 19), NOW), "Resets in 2h 35m  (7:00 PM)")
        self.assertEqual(claude.reset_text(datetime(2026, 12, 23, 18), NOW), "Resets in 2d 1h  (Wed 6:00 PM)")

    def test_pace(self):
        session, week = claude.parse_usage(REPLY, NOW)
        self.assertAlmostEqual(session.elapsed(NOW), (2 + 25 / 60) / 5)
        self.assertAlmostEqual(week.elapsed(NOW), 1 - (49 + 35 / 60) / 168)
        self.assertEqual(session.elapsed(NOW + timedelta(hours=9)), 1)
        self.assertIsNone(claude.Limit("Session", 12, None, timedelta(hours=5)).elapsed(NOW))
        self.assertIsNone(claude.parse_length(" · resets Dec 21, 7pm"))

    def test_bad_replies(self):
        self.assertEqual(len(fetch()), 2)
        with self.assertRaises(claude.UsageError):
            fetch(result="Something else entirely")
        with self.assertRaises(claude.UsageError):
            fetch(is_error=True, result="Not logged in")
        with self.assertRaises(claude.UnsupportedError):  # it went to the model, so must not be repeated
            fetch(num_turns=1)


class FakeScreen:
    size = (480, 320)

    def __init__(self, log):
        self.log = log

    def __getattr__(self, name):
        return lambda *args: self.log.append(name)


class FakeDisplay:
    """Goes through `states`, one per pass of the main loop, then stops the program."""

    def __init__(self, states, log):
        self.states, self.log = states, log
        self.changed = mock.Mock(spec=threading.Event)
        self.changed.wait.side_effect = self.advance

    @property
    def on(self):
        return self.states[0]

    def advance(self, seconds):
        self.log.append("|")
        self.states.pop(0)
        if not self.states:
            self.states = [True]
            claude.stop()

    def close(self):
        pass


class DisplayOffTest(unittest.TestCase):
    def run_with(self, states):
        log = []

        def fetch():
            log.append("fetch")
            return [claude.Limit("Session", 12, None)]

        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.dict(os.environ, LOCALAPPDATA=folder),
            mock.patch.object(claude, "Screen", lambda *args: FakeScreen(log)),
            mock.patch.object(claude, "DisplayWatcher", lambda: FakeDisplay(states, log)),
            mock.patch.object(claude, "fetch_usage", fetch),
            mock.patch("builtins.print"),
        ):
            claude.run(None, 90, 30)
        return " ".join(log)

    def test_goes_dark_then_lights_up_before_checking_usage(self):
        self.assertEqual(
            self.run_with([True, False, False, True, True]),
            "fetch show on sync | off sync | sync | show on sync | fetch show sync | clear sync close",
        )

    def test_brightness_changes_while_running_but_not_while_dark(self):
        with mock.patch.object(claude, "saved_brightness", side_effect=[70, 40, 40, 20]):
            self.assertEqual(
                self.run_with([True, True, True, False, True]),
                "fetch show on sync | show brightness sync | show sync | off sync | show on sync | clear sync close",
            )

    def test_stopping_while_dark_turns_the_screen_back_on(self):
        self.assertEqual(self.run_with([False]), "off sync | clear on sync close")


if __name__ == "__main__":
    unittest.main()
