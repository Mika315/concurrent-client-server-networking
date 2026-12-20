"""User-facing output is safe to render even with untrusted server text."""

import io
import unittest
from unittest.mock import patch

# Import the actual submission modules, not duplicate test copies.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "submission"))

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


    def test_required_discovery_message_is_preserved(self):
        with patch("sys.stdout", new_callable=io.StringIO) as out:
            ui.show_started("")
            self.assertEqual(out.getvalue(), "Terminal started, listening for offers...\n")

    def test_vaad_theme_and_error_details(self):
        with patch("sys.stdout", new_callable=io.StringIO) as out:
            ui.show_welcome()
            ui.show_error(OSError("connection refused"))
            text = out.getvalue()
            self.assertIn("RATION TERMINAL - THE VAAD", text)
            self.assertIn("Welcome! We are the Vaad.", text)
            self.assertIn("connection refused", text)
            self.assertIn("We'll be back soon.", text)
