from __future__ import annotations

import io
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from agents_owl.cli import PairRuntimeRecord, choose_pair_session, print_pair_table


class SessionDisplayTests(unittest.TestCase):
    def render(self, *, tty: bool = True, **environment: str) -> str:
        pairs = [
            PairRuntimeRecord("live-pair", "peer", Path("/repo"), "live.sock", "claude"),
            PairRuntimeRecord("old-pair", "peer", Path("/repo"), "old.sock", "codex"),
        ]
        output = io.StringIO()
        with patch.dict(os.environ, {"TERM": "xterm-256color", "NO_COLOR": "", **environment}), patch(
            "agents_owl.cli.sys.stdout", output,
        ), patch.object(output, "isatty", return_value=tty), patch(
            "agents_owl.cli.runtime_state", side_effect=["running", "orphaned"],
        ):
            print_pair_table(pairs)
        return output.getvalue()

    def test_running_rows_are_highlighted_without_changing_text(self) -> None:
        colored, plain = self.render(), self.render(tty=False)
        self.assertEqual(colored.count("\033[1;32m"), 1)
        self.assertEqual(colored.replace("\033[1;32m", "").replace("\033[0m", ""), plain)
        for row in colored.splitlines():
            self.assertEqual(row.startswith("\033[1;32m"), "running" in row)
            self.assertEqual(row.endswith("\033[0m"), "running" in row)

    def test_plain_output_when_redirected_or_color_is_disabled(self) -> None:
        self.assertNotIn("\033", self.render(tty=False))
        for environment in ({"NO_COLOR": "1"}, {"TERM": "dumb"}):
            with self.subTest(environment=environment):
                self.assertNotIn("\033", self.render(**environment))

    def test_running_first_is_stable_and_selection_uses_displayed_snapshot(self) -> None:
        pairs = [
            PairRuntimeRecord(name, "peer", Path("/repo"), name + ".sock", "codex")
            for name in ("old-pair", "live-pair", "other-old-pair", "other-live-pair")
        ]
        output = io.StringIO()
        with patch("agents_owl.cli.sys.stdout", output), patch(
            "agents_owl.cli.runtime_state", side_effect=["orphaned", "running", "exited", "running"],
        ) as state:
            choices = print_pair_table(pairs)
        expected = [pairs[1], pairs[3], pairs[0], pairs[2]]
        self.assertEqual(choices, expected)
        self.assertEqual(state.call_count, 4)
        for index, (row, record) in enumerate(zip(output.getvalue().splitlines()[1:], expected), 1):
            self.assertEqual(int(row.split()[0]), index)
            self.assertTrue(row.endswith(record.native_name))
            with patch("builtins.input", return_value=str(index)), patch(
                "agents_owl.cli.runtime_state", side_effect=AssertionError("must not re-sort"),
            ):
                self.assertIs(choose_pair_session(choices), record)


if __name__ == "__main__":
    unittest.main()
