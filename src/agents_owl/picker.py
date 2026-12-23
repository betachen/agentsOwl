"""Choose one cell of a short printed table with the keyboard, without taking over the screen."""

from __future__ import annotations

from contextlib import contextmanager
import os
import select
import sys
import termios
from typing import Callable, Iterator, Sequence


ARROWS = {b"A": "up", b"B": "down", b"C": "right", b"D": "left"}


def can_pick() -> bool:
    """Tell whether both ends are a terminal that can move its cursor."""

    return sys.stdin.isatty() and sys.stdout.isatty() and os.environ.get("TERM", "dumb") != "dumb"


def read_key(fd: int) -> str:
    """Return an arrow name, a lower-case character, or nothing for any other key."""

    byte = os.read(fd, 1)
    if byte in (b"", b"\x04"):  # closed input, Ctrl+D
        return "q"
    if byte != b"\x1b":
        return byte.decode("latin-1").lower()
    # Arrows arrive as ESC [ A or ESC O A, possibly with parameters. A lone Esc
    # is ignored: over a slow connection it may be the start of an arrow.
    prefix = True
    while select.select([fd], [], [], 0.1)[0]:
        byte = os.read(fd, 1)
        if prefix and byte in (b"[", b"O"):
            prefix = False
        elif prefix or not byte:
            return ""
        elif b"@" <= byte <= b"~":
            return ARROWS.get(byte, "")
    return ""


@contextmanager
def key_input(fd: int) -> Iterator[None]:
    """Deliver keys at once and unechoed, and restore the terminal in every case."""

    saved = termios.tcgetattr(fd)
    mode = termios.tcgetattr(fd)
    mode[3] &= ~(termios.ICANON | termios.ECHO)
    mode[6][termios.VMIN], mode[6][termios.VTIME] = 1, 0
    mode[6][termios.VSUSP] = b"\0"  # Ctrl+Z would leave a half-drawn list behind
    termios.tcsetattr(fd, termios.TCSADRAIN, mode)
    try:
        # Hide the cursor and cut long lines, so that each stays on one row.
        sys.stdout.write("\x1b[?25l\x1b[?7l")
        yield
    finally:
        sys.stdout.write("\r\x1b[K\x1b[?7h\x1b[?25h")
        sys.stdout.flush()
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)


def pick(
    lines: Callable[[int, str], list[str]], columns: Sequence[Sequence[str]], hint: str,
) -> tuple[int, str] | None:
    """Return the chosen row and column, or None when the user quits.

    `lines(row, column)` renders a header and one line per row; `columns` names
    what can be chosen in each row, the default first.
    """

    fd, row, column, typed = sys.stdin.fileno(), 0, columns[0][0], ""
    drawn, drawn_size = 0, None
    with key_input(fd):
        while True:
            # Moving sideways is remembered only where the column exists.
            current = column if column in columns[row] else columns[row][0]
            size = os.get_terminal_size(sys.stdout.fileno())
            header, *body = lines(row, current)
            # Header, blank line and hint stay visible in a low window.
            visible = max(1, size.lines - 3) if size.lines else len(body)
            first = max(0, min(row - visible // 2, len(body) - visible))
            screen = [header, *body[first:first + visible], "", hint]
            # A resized terminal may have rewrapped the old list: draw a new one.
            if drawn and size == drawn_size:
                sys.stdout.write(f"\r\x1b[{drawn - 1}A")
            elif drawn:
                sys.stdout.write("\r\n")
            sys.stdout.write("\r\n".join(f"{line}\x1b[K" for line in screen))
            sys.stdout.flush()
            drawn, drawn_size = len(screen), size

            try:
                key = read_key(fd)
            except KeyboardInterrupt:
                key = "q"
            if key.isdecimal():
                # "1" then "1" reaches row 11; a digit that fits no row starts over.
                number = next((text for text in (typed + key, key) if 1 <= int(text) <= len(columns)), "")
                typed = number
                if number:
                    row = int(number) - 1
                continue
            typed = ""
            if key == "q":
                return None
            if key in ("\r", "\n"):
                return row, current
            if key in ("up", "down"):
                row = (row + (1 if key == "down" else -1)) % len(columns)
            elif key in ("left", "right"):
                position = columns[row].index(current) + (1 if key == "right" else -1)
                column = columns[row][max(0, min(position, len(columns[row]) - 1))]
            elif key == "p" and "peer" in columns[row]:
                column = "peer"
