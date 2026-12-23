from __future__ import annotations

import io
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from agents_owl.cli import PairRuntimeRecord, PairTable, choose_pair_session, pair_table


def pair(name: str, worker: str | None, peer: str | None, repo: str = "/work/repo") -> list[PairRuntimeRecord]:
    """Build the listed sessions of one pair; the socket name carries the faked state."""

    return [
        PairRuntimeRecord(name, role, Path(repo), state, provider)
        for role, state, provider in (("worker", worker, "claude"), ("peer", peer, "codex"))
        if state
    ]


def flat(*pairs: list[PairRuntimeRecord]) -> list[PairRuntimeRecord]:
    return [record for records in pairs for record in records]


class SessionDisplayTests(unittest.TestCase):
    def render(
        self, records: list[PairRuntimeRecord], *, tty: bool = False, show_project: bool = False,
        selected: tuple[int, str] | None = None, **environment: str,
    ) -> tuple[str, PairTable]:
        output = io.StringIO()
        with patch.dict(os.environ, {"TERM": "xterm-256color", "NO_COLOR": "", **environment}), patch(
            "agents_owl.cli.sys.stdout", output,
        ), patch.object(output, "isatty", return_value=tty), patch(
            "agents_owl.cli.runtime_state", side_effect=lambda socket: socket,
        ) as state:
            table = pair_table(records, show_project=show_project)
            text = "\n".join(table.lines(*selected or ()))
        self.assertEqual(state.call_count, len(records))
        return text, table

    def choose(self, table: PairTable, answer: tuple[int, str]) -> tuple[PairRuntimeRecord, list[list[str]], str]:
        with patch("agents_owl.cli.pick", return_value=answer) as pick, patch(
            "agents_owl.cli.runtime_state", side_effect=AssertionError("must not re-sort"),
        ):
            record = choose_pair_session(table)
        _, columns, hint = pick.call_args.args
        return record, columns, hint

    def test_each_pair_is_one_line_with_both_roles(self) -> None:
        records = flat(pair("demo", "running", "exited"), pair("a-longer-name", "exited", "orphaned"))
        self.assertEqual(self.render(records)[0].splitlines(), [
            "  #  pair           worker           peer",
            "  1  demo           claude running   codex  exited",
            "  2  a-longer-name  claude exited    codex  orphaned",
        ])
        self.assertEqual(self.render(records, show_project=True)[0].splitlines(), [
            "  #  pair           worker           peer             project",
            "  1  demo           claude running   codex  exited    repo",
            "  2  a-longer-name  claude exited    codex  orphaned  repo",
        ])

    def test_color_follows_the_worker_and_pink_marks_a_peer_running_alone(self) -> None:
        green, pink, end = "\033[1;32m", "\033[1;38;5;213m", "\033[0m"
        records = flat(
            pair("both", "running", "running"),
            pair("work", "running", "exited"),
            pair("peer", "exited", "running"),
            pair("none", "orphaned", "exited"),
        )
        colored, plain = self.render(records, tty=True)[0], self.render(records)[0]
        self.assertEqual(colored.splitlines()[1:], [
            f"{green}  1  both{end}  {green}claude running{end}   {green}codex  running{end}",
            f"{green}  2  work{end}  {green}claude running{end}   codex  exited",
            f"{pink}  3  peer{end}  claude exited    {pink}codex  running{end}",
            "  4  none  claude orphaned  codex  exited",
        ])
        for code in (green, pink, end):
            colored = colored.replace(code, "")
        self.assertEqual(colored, plain)

    def test_plain_output_when_redirected_or_color_is_disabled(self) -> None:
        records = pair("demo", "running", "running")
        self.assertNotIn("\033", self.render(records)[0])
        for environment in ({"NO_COLOR": "1"}, {"TERM": "dumb"}):
            with self.subTest(environment=environment):
                self.assertNotIn("\033", self.render(records, tty=True, **environment)[0])

    def test_the_selected_session_is_a_block_in_its_own_color(self) -> None:
        records = flat(pair("work", "running", "exited"), pair("peer", "exited", "running"))
        for selected, block in (
            ((0, "worker"), "\033[1;32;7mclaude running \033[0m"),
            ((0, "peer"), "\033[7mcodex  exited  \033[0m"),
            ((1, "peer"), "\033[1;38;5;213;7mcodex  running \033[0m"),
            ((0, "pair"), "\033[1;32;7m  1  work\033[0m"),
        ):
            with self.subTest(selected=selected):
                text = self.render(records, tty=True, selected=selected)[0]
                self.assertIn(block, text)
                self.assertEqual(text.count("7m"), 1)
        # The block is the only sign of the position, so it stays without color.
        text = self.render(records, tty=True, selected=(0, "worker"), NO_COLOR="1")[0]
        self.assertEqual((text.count("\033[7mclaude running \033[0m"), text.count("\033[")), (1, 2))

    def test_running_workers_come_first_and_a_running_peer_alone_does_not_count(self) -> None:
        output, table = self.render(flat(
            pair("old", "exited", "exited"),
            pair("peer-only", "exited", "running"),
            pair("live", "running", "exited"),
            pair("other-live", "running", "running"),
        ))
        expected = ["live", "other-live", "old", "peer-only"]
        self.assertEqual([line.split()[:2] for line in output.splitlines()[1:]],
                         [[str(index), name] for index, name in enumerate(expected, 1)])
        for index, name in enumerate(expected):
            for role in ("worker", "peer"):
                record, columns, hint = self.choose(table, (index, role))
                self.assertEqual((record.pair, record.role), (name, role))
                self.assertEqual(columns, [["worker", "peer"]] * 4)
                self.assertIn("worker/peer", hint)

    def test_a_list_of_peers_orders_and_opens_peers(self) -> None:
        output, table = self.render(flat(pair("old", None, "exited"), pair("live", None, "running")))
        self.assertNotIn("worker", output)
        record, columns, hint = self.choose(table, (0, "peer"))
        self.assertEqual((record.pair, record.role, columns), ("live", "peer", [["peer"], ["peer"]]))
        self.assertNotIn("worker/peer", hint)

    def test_a_session_left_out_by_a_filter_is_blank_and_cannot_be_chosen(self) -> None:
        output, table = self.render(flat(pair("one", "exited", None), pair("two", None, "exited")))
        self.assertEqual(output.splitlines()[1:], [
            "  1  one   claude exited",
            "  2  two                    codex  exited",
        ])
        self.assertEqual(self.choose(table, (1, "peer"))[1], [["worker"], ["peer"]])


if __name__ == "__main__":
    unittest.main()
