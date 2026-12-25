"""Mark a tab whose agent has finished until the user looks at it.

A special case for terminals that ignore the bell of a background tab, such as
GNOME Terminal. Change MARK for another icon. `ff -n` connects without it, and
then nothing here runs.

    terminal <-> this process <-> pty <-> dtach client <-> runtime with the agent

The agent rings the bell when a turn ends; the terminal reports when its tab
gains or loses focus. All bytes pass unchanged in both directions. The only
addition is a title sequence, written between two complete sequences of the
agent. The runtime is not involved: if this process fails, only the connection
ends and the agent keeps working.
"""

from __future__ import annotations

from contextlib import suppress
import fcntl
import os
import pty
import re
import select
import signal
import sys
import termios
import tty


MARK = "🍎"
enabled = True  # cleared by ff -n

FOCUS_REPORTS_ON = b"\x1b[?1004h"
FOCUS_REPORTS_OFF = b"\x1b[?1004l"
FOCUS_REPORT = re.compile(rb"\x1b\[([IO])")  # I: the tab gained focus, O: it lost it

# What matters in the output. A BEL also ends titles and other strings, so these
# are matched whole; only a BEL outside of them is the bell.
SEQUENCE = re.compile(
    rb"""
      (?P<bell> \x07 )
    | \x1b\] [02]; (?P<title> [^\x07\x1b]* ) (?: \x07 | \x1b\\ )
    | (?P<string> \x1b\] [^\x07\x1b]* (?: \x07 | \x1b\\ ) | \x1b[PX^_] [^\x1b]* \x1b\\ )
    # Cut off at the end of this read: an escape sequence or a UTF-8 character.
    | (?P<open> \x1b (?: \] [^\x07\x1b]* \x1b? | [PX^_] [^\x1b]* \x1b? | \[ [0-?]* [ -/]* | [ -/]* ) \Z
              | (?: [\xc2-\xf4] | [\xe0-\xf4][\x80-\xbf] | [\xf0-\xf4][\x80-\xbf]{2} ) \Z )
    """,
    re.VERBOSE,
)
OPEN_LIMIT = 1 << 20  # Longer than any real sequence: stop waiting for its end.


class UnseenMark:
    """Decide from the passing bytes when the title carries the mark."""

    def __init__(self) -> None:
        self.title = b""  # the agent's own title, as last seen
        self.focused = True  # until the terminal reports otherwise
        self.unseen = False
        self._open = b""  # cut off sequence that the terminal has already received
        self._overdue = False  # the title could not be restored inside that sequence
        self._recent = b""  # end of the input, in case a focus report is cut in two

    def current_title(self) -> bytes:
        return b"\x1b]0;" + (f"{MARK} ".encode() if self.unseen else b"") + self.title + b"\x07"

    def output(self, data: bytes) -> bytes:
        """Return output of the agent, with a title added where one is due."""

        text, sent, parts = self._open + data, len(self._open), []
        self._open = b""
        for found in SEQUENCE.finditer(text):
            if found.lastgroup == "open":
                self._open = found.group() if len(found.group()) < OPEN_LIMIT else b""
                continue
            if found.lastgroup == "bell" and not self.focused and not self.unseen:
                self.unseen = True
            elif found.lastgroup == "title":
                self.title = found["title"]
                if not self.unseen:
                    continue
            else:
                continue
            parts += [text[sent:found.end()], self.current_title()]
            sent = found.end()
        parts.append(text[sent:])
        if self._overdue and not self._open:
            self._overdue = False
            parts.append(self.current_title())
        return b"".join(parts)

    def input(self, data: bytes) -> bytes:
        """Watch the input for focus reports; return what to write to the terminal."""

        text = self._recent + data
        self._recent = text[-2:]
        reports = FOCUS_REPORT.findall(text)
        if reports:
            self.focused = reports[-1] == b"I"
        if not self.unseen or b"I" not in reports:
            return b""
        self.unseen = False
        self._overdue = bool(self._open)
        return b"" if self._overdue else self.current_title()


def watch_for_unseen_result(*, attaching: bool) -> None:
    """Return in a child on a terminal of its own; do nothing when disabled.

    The child goes on to run the dtach client as usual. The calling process
    stays between the two terminals and exits with the status of the child.
    """

    if not enabled or not (os.isatty(0) and os.isatty(1)):
        return
    marker = UnseenMark()
    sys.stdout.flush()
    sys.stderr.flush()
    try:
        settings, size = termios.tcgetattr(0), _window_size()
        child, master = pty.fork()
    except (OSError, termios.error):
        return  # Connect without the mark rather than not at all.
    if child == 0:
        termios.tcsetattr(0, termios.TCSANOW, settings)
        fcntl.ioctl(0, termios.TIOCSWINSZ, size)
        return

    def resize(*_: object) -> None:
        with suppress(OSError):
            fcntl.ioctl(master, termios.TIOCSWINSZ, _window_size())

    signal.signal(signal.SIGWINCH, resize)
    resize()
    try:
        tty.setraw(0, termios.TCSADRAIN)  # keep what was typed while connecting
        if attaching:
            # The agent asked for focus reports when it started, on another connection.
            _write(FOCUS_REPORTS_ON)
        _forward(master, marker)
    except OSError:
        pass  # The terminal is gone. Closing the pty below also ends the client.
    finally:
        os.close(master)
        _, status = os.waitpid(child, 0)
        with suppress(OSError, termios.error):
            termios.tcsetattr(0, termios.TCSADRAIN, settings)
            # Otherwise the shell would receive the reports as typed text.
            marker.focused, unseen, marker.unseen = True, marker.unseen, False
            _write(FOCUS_REPORTS_OFF + (marker.current_title() if unseen else b""))
    code = os.waitstatus_to_exitcode(status)
    raise SystemExit(code if code >= 0 else 128 - code)


def _forward(master: int, marker: UnseenMark) -> None:
    """Copy both directions until the client closes its terminal."""

    # A large paste must not block here while the client waits to write.
    os.set_blocking(master, False)
    pending = b""
    while True:
        readable, writable, _ = select.select([master] if pending else [master, 0], [master] if pending else [], [])
        if master in readable:
            try:
                data = os.read(master, 65536)
            except BlockingIOError:
                continue
            except OSError:  # Linux reports the closed terminal as an error.
                return
            if not data:
                return
            _write(marker.output(data))
        if writable:
            with suppress(BlockingIOError):
                pending = pending[os.write(master, pending):]
        if 0 in readable:
            pending = os.read(0, 65536)
            if not pending:
                return
            _write(marker.input(pending))


def _window_size() -> bytes:
    return fcntl.ioctl(0, termios.TIOCGWINSZ, bytes(8))


def _write(data: bytes) -> None:
    while data:
        data = data[os.write(1, data):]
