from __future__ import annotations

import io
import os
import pty
import select
import subprocess
import tempfile
import termios
import time
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from agents_owl.cli import initialize_pair
from agents_owl.picker import pick, read_key


ROOT = Path(__file__).resolve().parents[1]
BOTH = ["worker", "peer"]


class PickTests(unittest.TestCase):
    def press(
        self, columns: list[list[str]], *keys: str, height: int = 24,
    ) -> tuple[tuple[int, str] | None, list[str]]:
        output = io.StringIO()

        def lines(row: int, column: str) -> list[str]:
            return ["header", *(f"row{index}{f'<{column}>' if index == row else ''}" for index in range(len(columns)))]

        with patch("agents_owl.picker.key_input", return_value=nullcontext()), patch(
            "agents_owl.picker.sys.stdin"
        ), patch("agents_owl.picker.sys.stdout", output), patch.object(output, "fileno", return_value=1), patch(
            "agents_owl.picker.os.get_terminal_size", return_value=os.terminal_size((80, height)),
        ), patch("agents_owl.picker.read_key", side_effect=keys):
            choice = pick(lines, columns, "hint")
        last_screen = output.getvalue().rsplit("header", 1)[1].replace("\x1b[K", "").split("\r\n")[1:-2]
        return choice, last_screen

    def test_enter_opens_the_first_worker_and_keys_move_from_there(self) -> None:
        for keys, expected in (
            ("", (0, "worker")),
            ("p", (0, "peer")),
            ("2", (1, "worker")),
            ("2p", (1, "peer")),
            (["down"], (1, "worker")),
            (["up"], (2, "worker")),
            (["down"] * 3, (0, "worker")),
            (["right"], (0, "peer")),
            (["right", "right", "down"], (1, "peer")),
            (["right", "left", "left"], (0, "worker")),
            (["", "x", "9", "0"], (0, "worker")),
        ):
            with self.subTest(keys=keys):
                choice, screen = self.press([BOTH] * 3, *keys, "\r")
                self.assertEqual(choice, expected)
                self.assertEqual(screen[expected[0]], f"row{expected[0]}<{expected[1]}>")

    def test_two_digits_reach_later_rows_and_another_key_starts_a_new_number(self) -> None:
        for keys, row in (("11", 10), ("13", 2), ("2", 1), (["1", "", "1"], 0), (["1", "down", "1"], 0)):
            with self.subTest(keys=keys):
                self.assertEqual(self.press([BOTH] * 12, *keys, "\n")[0], (row, "worker"))

    def test_a_missing_side_is_skipped_but_the_chosen_side_is_kept(self) -> None:
        columns = [BOTH, ["worker"], BOTH]
        self.assertEqual(self.press(columns, "right", "down", "\r")[0], (1, "worker"))
        self.assertEqual(self.press(columns, "right", "down", "down", "\r")[0], (2, "peer"))
        self.assertEqual(self.press(columns, "2", "p", "\r")[0], (1, "worker"))

    def test_quitting_chooses_nothing(self) -> None:
        self.assertIsNone(self.press([BOTH], "q")[0])

    def test_a_low_window_scrolls_to_keep_the_choice_visible(self) -> None:
        for row in range(10):
            _, screen = self.press([BOTH] * 10, *str(row + 1), "\r", height=7)
            self.assertEqual(len(screen), 4)
            self.assertIn(f"row{row}<worker>", screen)

    def test_arrow_sequences_are_read_and_other_ones_ignored(self) -> None:
        for data, expected in (
            (b"\x1b[A", "up"), (b"\x1bOB", "down"), (b"\x1b[1;5C", "right"), (b"\x1b[D", "left"),
            (b"\x1b[3~", ""), (b"\x1b", ""), (b"\x1bq", ""), (b"P", "p"), (b"\r", "\r"), (b"\x04", "q"),
        ):
            with self.subTest(data=data):
                reader, writer = os.pipe()
                try:
                    os.write(writer, data)
                    self.assertEqual(read_key(reader), expected)
                    self.assertFalse(select.select([reader], [], [], 0)[0])
                finally:
                    os.close(reader)
                    os.close(writer)


class TerminalTests(unittest.TestCase):
    """Drive the real command on a pseudo-terminal."""

    def run_command(self, command: str, keys: bytes) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as directory:
            repo, state = Path(directory) / "repo", Path(directory) / "state"
            repo.mkdir()
            for name in ("one", "two"):
                initialize_pair(repo, state, name)
            environment = {**os.environ, "TERM": "xterm-256color", "PYTHONDONTWRITEBYTECODE": "1"}
            program = str(ROOT / "bin/agents-owl")
            arguments = [program, "--repo", str(repo), "--state-home", str(state), command]
            terminal, client = pty.openpty()
            # A session leader that opens a terminal is controlled by it, as Ctrl+C needs.
            process = subprocess.Popen(
                ["sh", "-c", 'tty=$1; shift; exec "$@" <"$tty" >"$tty" 2>&1', "sh", os.ttyname(client), *arguments],
                env=environment, start_new_session=True,
            )
            output, sent, deadline = b"", False, time.monotonic() + 20
            try:
                before = termios.tcgetattr(terminal)
                while time.monotonic() < deadline:
                    finished = process.poll() is not None
                    if select.select([terminal], [], [], 0.05)[0]:
                        output += os.read(terminal, 65536)
                    elif finished:
                        break
                    if not sent and b"q quit" in output:
                        self.assertFalse(termios.tcgetattr(terminal)[3] & termios.ICANON)
                        os.write(terminal, keys)
                        sent = True
                self.assertEqual(termios.tcgetattr(terminal), before)
            finally:
                process.kill()
                process.wait()
                os.close(terminal)
                os.close(client)
            self.assertTrue(sent, output)
            text = output.decode()
            self.assertGreater(text.rfind("\x1b[?25h"), text.rfind("\x1b[?25l"))
            self.assertGreater(text.rfind("\x1b[?7h"), text.rfind("\x1b[?7l"))
            return process.returncode, text

    def test_status_shows_the_pair_reached_with_an_arrow(self) -> None:
        code, text = self.run_command("status", b"\x1b[B\r")
        self.assertEqual(code, 0)
        self.assertIn("\r\npair: two\r\n", text.replace("\x1b[?7h\x1b[?25h", "\r\n"))

    def test_leaving_restores_the_terminal_and_opens_nothing(self) -> None:
        for keys in (b"q", b"\x03", b"\x04"):
            with self.subTest(keys=keys):
                code, text = self.run_command("sessions", keys)
                self.assertEqual(code, 0)
                self.assertNotIn("opening pair", text)
                self.assertNotIn("Traceback", text)


if __name__ == "__main__":
    unittest.main()
