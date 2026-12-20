"""User-facing output is safe to render even with untrusted server text."""

import io
import unittest
from unittest.mock import patch

import protocol
import terminal
import ui


class UITest(unittest.TestCase):
    def test_controls_removed(self):
        self.assertNotIn("\x1b", ui.clean_text("bad\x1b[31m"))
        self.assertNotIn("\n", ui.clean_text("one\ntwo"))

    def test_input_and_utf8_limit(self):
        with patch("builtins.input", side_effect=["", "é" * 17, "Ada"]):
            self.assertEqual(ui.ask_citizen(), "Ada")
        with patch("builtins.input", side_effect=["", "é" * 513, "Hello"]):
            self.assertEqual(ui.ask_petition([]), "Hello")

    def test_statistics_exclude_unavailable_results(self):
        stats = terminal.TerminalStats()
        stats.record(protocol.RESULT_GRANTED, "first", "ok", 2)
        stats.record(protocol.RESULT_DENIED, "second", "no", 4)
        stats.record(protocol.RESULT_UNAVAILABLE, "third", "error", 1)
        self.assertEqual((stats.wins, stats.total, stats.errors), (1, 2, 1))
        self.assertEqual((stats.win_rate, stats.average_wait), (50, 3))
        with patch("sys.stdout", new_callable=io.StringIO) as out:
            ui.show_statistics(stats)
            self.assertIn("Rations won: 1 of 2", out.getvalue())
