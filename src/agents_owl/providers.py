"""Arguments that keep provider sessions under AgentsOwl's control."""

from __future__ import annotations

import fcntl
import os
import sys
from pathlib import Path


def codex_thread_is_held(native_session_id: str) -> bool:
    """Return whether another process is the current writer of a Codex thread."""

    codex_home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
    try:
        with (codex_home / "thread-writer-locks" / f"{native_session_id}.lock").open("rb") as handle:
            fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError:
        return False
    return False


def codex_daemon_args(command: list[str], native_session_id: str | None = None) -> list[str]:
    """Return the arguments that keep a Codex TUI out of the shared daemon.

    A daemon-hosted conversation keeps working after its TUI is gone, where
    AgentsOwl can neither see nor stop it. Commands Codex runs in the background
    of a conversation are unaffected; they become children of the TUI.
    """

    if any(token == "--no-daemon" or token.split("=", 1)[0] == "--remote" for token in command[1:]):
        return []
    if native_session_id and codex_thread_is_held(native_session_id):
        # Opening it separately would only show Codex's "open in another app"
        # screen, so stay connected to whichever process holds it.
        print(
            f"warning: Codex conversation {native_session_id} is still held by another process, "
            "usually the shared Codex daemon; attaching through it. To move conversations out of the "
            "daemon, wait until all of them are idle, run `codex app-server daemon stop`, then resume",
            file=sys.stderr, flush=True,
        )
        return []
    return ["--no-daemon"]
