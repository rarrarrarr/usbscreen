import json
import subprocess
import unittest
from datetime import datetime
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
                claude.Limit("Session", 12, datetime(2026, 12, 21, 19)),
                claude.Limit("Week", 15, datetime(2026, 12, 23, 18)),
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

    def test_bad_replies(self):
        self.assertEqual(len(fetch()), 2)
        with self.assertRaises(claude.UsageError):
            fetch(result="Something else entirely")
        with self.assertRaises(claude.UsageError):
            fetch(is_error=True, result="Not logged in")
        with self.assertRaises(claude.UnsupportedError):  # it went to the model, so must not be repeated
            fetch(num_turns=1)


if __name__ == "__main__":
    unittest.main()
