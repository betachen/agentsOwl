from __future__ import annotations

import io
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from agents_owl.cli import (
    PairRuntimeRecord, choose_openable_session, choose_record,
    print_openable_session_table, print_session_table,
)
from agents_owl.registry import SessionRecord


class SessionDisplayTests(unittest.TestCase):
    def render(self, *, combined: bool, tty: bool = True, **environment: str) -> str:
        records = [
            SessionRecord("codex", "live", "live worker", "live", "worker", "/repo"),
            SessionRecord("claude", "old", "old worker", "old", "worker", "/repo"),
        ]
        pairs = [
            PairRuntimeRecord("live-pair", "peer", Path("/repo"), "live.sock", "claude"),
            PairRuntimeRecord("old-pair", "peer", Path("/repo"), "old.sock", "codex"),
        ]
        output = io.StringIO()
        with patch.dict(os.environ, {"TERM": "xterm-256color", "NO_COLOR": "", **environment}), patch(
            "agents_owl.cli.sys.stdout", output,
        ), patch.object(output, "isatty", return_value=tty), patch(
            "agents_owl.cli.runtime_lifecycle", side_effect=["running", "exited"],
        ), patch("agents_owl.cli.runtime_state", side_effect=["running", "orphaned"]):
            if combined:
                print_openable_session_table(records, pairs)
            else:
                print_session_table(records)
        return output.getvalue()

    def test_all_running_rows_are_highlighted_without_changing_text(self) -> None:
        for combined in (False, True):
            with self.subTest(combined=combined):
                colored = self.render(combined=combined)
                plain = self.render(combined=combined, tty=False)
                self.assertEqual(colored.count("\033[1;32m"), 2 if combined else 1)
                self.assertEqual(colored.replace("\033[1;32m", "").replace("\033[0m", ""), plain)
                for row in colored.splitlines():
                    self.assertEqual(row.startswith("\033[1;32m"), "running" in row)
                    self.assertEqual(row.endswith("\033[0m"), "running" in row)

    def test_redirected_output_is_plain_text(self) -> None:
        self.assertNotIn("\033", self.render(combined=True, tty=False))

    def test_no_color_and_dumb_term_disable_highlight(self) -> None:
        for environment in ({"NO_COLOR": "1"}, {"TERM": "dumb"}):
            with self.subTest(environment=environment):
                self.assertNotIn("\033", self.render(combined=True, **environment))

    def test_running_first_is_stable_and_selection_uses_displayed_snapshot(self) -> None:
        records = [
            SessionRecord("claude", name, name, name, "worker", "/repo")
            for name in ("old-topic", "live-topic", "other-live-topic")
        ]
        pairs = [
            PairRuntimeRecord(name, "peer", Path("/repo"), name + ".sock", "codex")
            for name in ("old-pair", "live-pair", "other-old-pair")
        ]
        output = io.StringIO()
        with patch("agents_owl.cli.sys.stdout", output), patch(
            "agents_owl.cli.runtime_lifecycle", side_effect=["exited", "running", "running"],
        ) as topic_state, patch(
            "agents_owl.cli.runtime_state", side_effect=["orphaned", "running", "exited"],
        ) as pair_state:
            choices = print_openable_session_table(records, pairs)
        expected = [records[1], records[2], pairs[1], records[0], pairs[0], pairs[2]]
        self.assertEqual(choices, expected)
        self.assertEqual(topic_state.call_count, 3)
        self.assertEqual(pair_state.call_count, 3)
        for index, (row, record) in enumerate(zip(output.getvalue().splitlines()[1:], expected), 1):
            self.assertEqual(int(row.split()[0]), index)
            self.assertTrue(row.endswith(record.native_name))
            with patch("agents_owl.cli.sys.stdin.isatty", return_value=True), patch(
                "agents_owl.cli.sys.stdout.isatty", return_value=True,
            ), patch("builtins.input", return_value=str(index)), patch(
                "agents_owl.cli.runtime_state", side_effect=AssertionError("must not re-sort"),
            ), patch(
                "agents_owl.cli.runtime_lifecycle", side_effect=AssertionError("must not re-sort"),
            ):
                self.assertIs(choose_openable_session(choices), record)

    def test_topic_selector_uses_same_running_first_numbering(self) -> None:
        records = [
            SessionRecord("claude", name, name, name, "worker", "/repo")
            for name in ("old-topic", "live-topic")
        ]
        with patch("agents_owl.cli.sys.stdin.isatty", return_value=True), patch(
            "agents_owl.cli.sys.stdout", io.StringIO(),
        ) as output, patch.object(output, "isatty", return_value=True), patch(
            "agents_owl.cli.runtime_lifecycle", side_effect=["exited", "running"],
        ), patch("builtins.input", return_value="1"):
            self.assertIs(choose_record(records), records[1])
