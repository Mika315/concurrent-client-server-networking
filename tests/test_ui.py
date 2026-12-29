"""User-facing output is safe to render even with untrusted server text."""

import io
import re
import unittest
from unittest.mock import patch

# Import the actual submission modules, not duplicate test copies.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "submission"))

import depot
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


    def test_steps_and_verdict_panel(self):
        with patch("sys.stdout", new_callable=io.StringIO) as out:
            ui.show_step(2)
            ui.show_verdict(protocol.RESULT_UNAVAILABLE, "Boris", "down", 1.5)
            text = out.getvalue()
            self.assertIn("● Write a petition ── ◉ Find a Depot ── ○ Wait", text)
            self.assertIn("OVERSEER UNAVAILABLE", text)
            self.assertIn("Waited: 1.5s", text)

    def test_failed_petition_can_be_reused(self):
        stats = terminal.TerminalStats()
        stats.record_failure("Please send this again")
        self.assertEqual((stats.errors, stats.total), (1, 0))
        with patch("builtins.input", return_value="#1"), \
                patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(ui.ask_petition(stats.entries), "Please send this again")
            self.assertIn("FAIL", out.getvalue())

    def test_animation_frames_keep_a_fixed_size(self):
        sizes = {tuple(len(row) for row in ui.eye_scene(tick)) for tick in range(100)}
        self.assertEqual(len(sizes), 1)
        self.assertLess(max(sizes.pop()), ui.FANCY_WIDTH)
        self.assertEqual(len({len(ui.route_line(tick)) for tick in range(100)}), 1)

    def test_chat_boxes_have_straight_edges(self):
        with patch("sys.stdout.isatty", return_value=True, create=True):
            text = "שלום 漢字 hello " * 12
            boxes = [ui.bubble("Ada", text, mine=True), ui.bubble("Ada", text),
                     ui.poll("Ada", text, [("yes", 3), ("no", 0)]),
                     ui.poll("Ada", "empty?", [("yes", 0)], ["note"], mine=True)]
        for box in boxes:
            plain = re.sub(r"\x1b\[[0-9;]*m", "", box).split("\n")
            self.assertEqual(len({ui.display_width(row) for row in plain}), 1)
            self.assertLess(ui.display_width(plain[0]), 80)

    def test_wrapped_rows_never_pass_the_limit(self):
        for text in ("word " * 50, "🍕😀" * 60, "配給を " * 40, "x" * 300, " lead 🍕", ""):
            rows = ui.wrap_text(text, 11)
            self.assertLessEqual(max(ui.display_width(row) for row in rows), 11)
            self.assertEqual("".join(rows).replace(" ", ""), text.replace(" ", ""))

    def test_verdict_title_is_bold_and_colored(self):
        with patch("sys.stdout.isatty", return_value=True, create=True):
            box = ui.bubble("The Overseer", "text", title="RATION GRANTED", color=ui.GREEN)
        self.assertIn(ui.BOLD + ui.GREEN + "RATION GRANTED", box)

    def test_waiting_screen_fits_the_smallest_animated_window(self):
        with patch("sys.stdout.isatty", return_value=True, create=True):
            message = ui.overseer_message(99, typing=True).split("\n")
            chat = ui.wait_poll(99).split("\n")
        self.assertLess(2 + len(message) + len(chat), ui.FANCY_HEIGHT)

    def test_sent_petition_appears_in_the_chat(self):
        with patch("sys.stdout", new_callable=io.StringIO) as out:
            ui.show_sent("Ada", "I am hungry\x1b[31m")
        self.assertIn("Ada: I am hungry", out.getvalue())
        self.assertNotIn("\x1b", out.getvalue())

    def test_bar_handles_zero_total_and_overflow(self):
        self.assertNotIn("█", ui.usage_bar(0, 0))
        self.assertNotIn("░", ui.usage_bar(5, 3))

    def test_dashboard_accepts_the_depot_snapshot(self):
        text = ui.depot_dashboard(depot.DepotStats().snapshot())
        self.assertIn("Pairs judged:             0", text)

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
            self.assertIn("Your petition is saved", text)
