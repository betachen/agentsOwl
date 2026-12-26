from __future__ import annotations

import fcntl
import os
import pty
import select
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from agents_owl.cli import main
from agents_owl.unseen_mark import UnseenMark, watch_for_unseen_result


LEAVE, RETURN = b"\x1b[O", b"\x1b[I"
MARKED, PLAIN = "\x1b]0;🍎 task\x07".encode(), b"\x1b]0;task\x07"

# Stands in for an agent: `b` finishes a turn, `s` reports the size, `q` exits.
AGENT = """
import os, tty
tty.setraw(0)
os.write(1, b'\\x1b[?1004h\\x1b]0;task\\x07READY')
received = 0
while True:
    data = os.read(0, 65536)
    received += data.count(b'x')
    if b'b' in data:
        os.write(1, b'\\x07RANG')
    if b's' in data:
        size = os.get_terminal_size(0)
        os.write(1, f'SIZE {size.lines} {size.columns} GOT {received}.'.encode())
    if b'q' in data:
        break
"""


def finished(title: bytes = b"task") -> UnseenMark:
    marker = UnseenMark()
    marker.output(b"\x1b]0;" + title + b"\x07")
    marker.input(LEAVE)
    return marker


class UnseenMarkTests(unittest.TestCase):
    def test_a_bell_marks_the_tab_until_the_user_returns(self) -> None:
        marker = finished()
        self.assertEqual(marker.output(b"done\x07more"), b"done\x07" + MARKED + b"more")
        self.assertEqual(marker.output(b"\x07"), b"\x07")
        self.assertEqual(marker.input(b"\x1b[A"), b"")
        self.assertEqual(marker.input(RETURN), PLAIN)
        # Seen once, it stays seen after leaving again.
        self.assertEqual(marker.input(LEAVE), b"")
        self.assertEqual(marker.input(RETURN), b"")
        self.assertEqual(marker.output(b"\x07"), b"\x07")

    def test_the_mark_survives_new_titles_of_the_agent(self) -> None:
        marker = finished()
        marker.output(b"\x07")
        for title in (b"\x1b]0;next\x07", b"\x1b]2;next\x1b\\"):
            self.assertEqual(marker.output(title), title + "\x1b]0;🍎 next\x07".encode())
        self.assertEqual(marker.output(b"\x1b]1;icon\x07"), b"\x1b]1;icon\x07")
        self.assertEqual(marker.input(RETURN), b"\x1b]0;next\x07")

    def test_a_bell_that_ends_another_sequence_does_not_count(self) -> None:
        for data in (
            b"\x1b]0;task\x07", b"\x1b]52;c;QUJD\x07", b"\x1b]8;;http://x\x07", b"\x1b]777;precmd\x07",
            b"\x1bP1;\x07data\x1b\\",
        ):
            with self.subTest(data=data):
                self.assertEqual(finished().output(data), data)

    def test_output_cut_anywhere_is_marked_the_same_and_never_changed(self) -> None:
        data = "a\x1b[1;31mé🔔\x1b]8;;u\x07\x1b(B\x07\x1b]0;tâche\x1b\\\x1bPq\x07\x1b\\z\x07".encode()
        whole = finished().output(data)
        self.assertEqual(whole.count("🍎 ".encode()), 2)
        for cut in range(len(data) + 1):
            with self.subTest(cut=cut):
                marker = finished()
                self.assertEqual(marker.output(data[:cut]) + marker.output(data[cut:]), whole)
        marker = finished()
        self.assertEqual(b"".join(marker.output(bytes([byte])) for byte in data), whole)

    def test_a_title_is_never_written_into_a_cut_sequence(self) -> None:
        for start, end in ((b"\x1b[38;5", b";1m"), (b"\x1b]8;;http", b"://x\x07"), (b"\xf0\x9f", b"\x94\x94"), (b"\x1b", b"[m")):
            with self.subTest(start=start):
                marker = finished()
                marker.output(b"\x07" + start)
                self.assertEqual(marker.input(RETURN), b"")
                self.assertEqual(marker.output(end), end + PLAIN)

    def test_focus_reports_are_found_when_cut_or_among_typed_text(self) -> None:
        for reads in ((b"\x1b", b"[I"), (b"\x1b[", b"I"), (b"abc\x1b[Idef",), (RETURN + LEAVE,)):
            with self.subTest(reads=reads):
                marker = finished()
                marker.output(b"\x07")
                self.assertEqual(b"".join(marker.input(data) for data in reads), PLAIN)

    def test_ff_n_turns_it_off_with_and_without_a_command(self) -> None:
        for argv, expected in (([], True), (["i"], True), (["-n"], False), (["--no-mark", "i"], False)):
            with self.subTest(argv=argv), patch("agents_owl.unseen_mark.enabled", True), patch(
                "agents_owl.cli.command_sessions"
            ) as sessions, patch("agents_owl.unseen_mark.os.isatty", return_value=True), patch(
                "agents_owl.unseen_mark.pty.fork", side_effect=OSError
            ) as fork, patch("agents_owl.unseen_mark.termios.tcgetattr"), patch(
                "agents_owl.unseen_mark._window_size"
            ):
                main(argv)
                sessions.assert_called_once()
                watch_for_unseen_result(attaching=True)
                self.assertEqual(fork.called, expected)


@unittest.skipUnless(shutil.which("dtach"), "dtach is required for PTY integration")
class ConnectionTests(unittest.TestCase):
    """Act as the terminal of a real connection."""

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory(prefix="owl-mark-")
        self.addCleanup(directory.cleanup)
        self.socket = Path(directory.name) / "runtime.sock"
        # A failed test must not leave its agent running.
        self.addCleanup(lambda: self.socket.exists() and subprocess.run(
            ["dtach", "-p", str(self.socket)], input=b"q", stderr=subprocess.DEVNULL, timeout=3,
        ))

    def connect(self, call: str) -> None:
        self.master, self.slave = pty.openpty()
        self.addCleanup(os.close, self.master)
        self.addCleanup(os.close, self.slave)
        self.resize(28, 127)
        self.settings = termios.tcgetattr(self.slave)
        code = f"import sys; from pathlib import Path; from agents_owl.session_manager import *; {call}"
        self.client = subprocess.Popen(
            [sys.executable, "-c", code, str(self.socket), AGENT],
            stdin=self.slave, stdout=self.slave, stderr=self.slave, start_new_session=True,
            env={**os.environ, "TERM": "xterm-256color"},
            preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0),
        )
        self.addCleanup(self.stop)

    def stop(self) -> None:
        if self.client.poll() is None:
            self.client.kill()
        self.client.wait(timeout=3)

    def resize(self, rows: int, columns: int) -> None:
        fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("@4H", rows, columns, 0, 0))

    def press(self, keys: bytes, expected: bytes) -> bytes:
        output, deadline = b"", time.monotonic() + 5
        while keys or expected not in output:
            self.assertLess(time.monotonic(), deadline, output[-500:])
            readable, writable, _ = select.select([self.master], [self.master] if keys else [], [], 0.05)
            if readable:
                output += os.read(self.master, 65536)
            if writable:
                keys = keys[os.write(self.master, keys[:1024]):]
        return output

    def test_mark_through_launch_detach_and_reconnect(self) -> None:
        self.connect("launch_runtime(Path(sys.argv[1]), Path('/'), [sys.executable, '-c', sys.argv[2]], {})")
        self.press(b"", b"READY")
        self.assertNotIn(MARKED, self.press(b"b", b"RANG"))
        self.press(LEAVE + b"b", b"\x07" + MARKED + b"RANG")
        self.press(RETURN, PLAIN)

        # Size changes and a paste larger than any buffer reach the agent.
        self.resize(35, 100)
        time.sleep(0.2)
        self.press(b"x" * 300_000 + b"s", b"SIZE 35 100 GOT 300000.")

        # Leaving turns the reports off and gives the terminal back as it was.
        self.press(b"\x1c", b"\x1b[?1004l")
        self.assertEqual(self.client.wait(timeout=3), 0)
        self.assertEqual(termios.tcgetattr(self.slave), self.settings)

        # The agent does not ask for reports again; the new connection must.
        self.connect("attach_runtime(sys.argv[1], 'claude')")
        self.press(b"", b"\x1b[?1004h")
        self.press(LEAVE + b"b", "\x07\x1b]0;🍎 ".encode())

        # A lost SSH connection ends the clients but not the agent.
        os.killpg(self.client.pid, signal.SIGHUP)
        self.assertEqual(self.client.wait(timeout=3), -signal.SIGHUP)
        self.connect("attach_runtime(sys.argv[1], 'claude')")
        self.press(b"s", b"GOT 300000.")
        self.press(b"q", b"\x1b[?1004l")
        self.assertEqual(self.client.wait(timeout=3), 0)
        self.assertFalse(self.socket.exists())

    def test_a_failing_client_reports_its_error_and_status(self) -> None:
        self.connect("launch_runtime(Path(sys.argv[1]), Path('/missing'), ['true'], {})")
        output = self.press(b"", b"\x1b[?1004l")
        self.assertIn(b"could not start protected runtime", output)
        self.assertEqual(self.client.wait(timeout=3), 1)


if __name__ == "__main__":
    unittest.main()
