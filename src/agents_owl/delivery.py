"""Hand one message to an agent through its provider's own channel, at most once."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

# Outcomes. None of them says that the agent has read the message, let alone
# finished the task. UNAVAILABLE is reserved for proof that nothing was sent.
SUBMITTED, UNAVAILABLE, UNKNOWN = "submitted", "unavailable", "unknown"
CODEX_QUEUE_TIMEOUT = 15
CLAUDE_CONFIRM_TIMEOUT = 5.0


def queue_codex_message(native_session_id: str, message: str) -> tuple[str, str]:
    """Queue a message for a Codex conversation, which may be closed.

    Returns the outcome and the reason for a failure. Unless Codex provably
    refused, it may have stored the message before the failure became visible.
    """

    executable = shutil.which("codex")
    if not executable:
        return UNAVAILABLE, "codex executable not found"
    try:
        process = subprocess.Popen(
            [executable, "queue", "--thread", native_session_id, "--message", message],
            text=True,
            errors="replace",
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
    except OSError as exc:
        return UNAVAILABLE, f"could not start codex: {exc.strerror or exc}"
    with process:
        try:
            _, stderr = process.communicate(timeout=CODEX_QUEUE_TIMEOUT)
        except subprocess.TimeoutExpired:
            process.kill()
            return UNKNOWN, f"codex queue timed out after {CODEX_QUEUE_TIMEOUT}s"
        except (OSError, KeyboardInterrupt) as exc:
            process.kill()
            return UNKNOWN, f"codex queue was interrupted ({type(exc).__name__})"
    if process.returncode == 0:
        return SUBMITTED, ""
    reason = f"codex queue exited with {process.returncode}: {stderr.strip()[-500:]}"
    # Codex rejects unknown arguments before doing any work, for example when
    # this version has no queue command, and looks the thread up before storing.
    rejected_arguments = process.returncode == 2 and "For more information, try '--help'" in stderr
    unknown_thread = (
        "thread/queue/add failed" in stderr
        and f"no rollout found for thread id {native_session_id}" in stderr
    )
    return (UNAVAILABLE if rejected_arguments or unknown_thread else UNKNOWN), reason


def _claude_home() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()


def claude_inbox(pid: int) -> tuple[str, str] | None:
    """Return the inbox socket and conversation of a running Claude process."""

    try:
        record = json.loads((_claude_home() / "sessions" / f"{pid}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict):
        return None
    inbox, native_session_id = record.get("messagingSocketPath"), record.get("sessionId")
    if not (isinstance(inbox, str) and inbox and isinstance(native_session_id, str) and native_session_id):
        return None
    return inbox, native_session_id


def post_claude_message(inbox: str, native_session_id: str, message: str) -> tuple[str, str]:
    """Post to a Claude session's documented inbox socket.

    Claude shows such a message as coming from another session, not from its
    user. The documentation covers the socket but not the message line; that
    line is what Claude Code itself suggests, and tests/live_contract.py checks
    it. The socket never answers, so the transcript has to confirm the message.
    """

    line = json.dumps({"type": "user", "message": {"role": "user", "content": message}}) + "\n"
    start = _transcript_size(native_session_id)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(5)
        try:
            connection.connect(inbox)
        except OSError as exc:
            return UNAVAILABLE, f"could not reach its message inbox: {exc.strerror or exc}"
        try:
            connection.sendall(line.encode())
            connection.shutdown(socket.SHUT_WR)
            return _confirm_claude_message(native_session_id, message, start)
        except (OSError, KeyboardInterrupt) as exc:
            return UNKNOWN, f"sending was interrupted ({type(exc).__name__})"


def _transcript(native_session_id: str) -> Path | None:
    return next((_claude_home() / "projects").glob(f"*/{native_session_id}.jsonl"), None)


def _transcript_size(native_session_id: str) -> int:
    path = _transcript(native_session_id)
    try:
        return path.stat().st_size if path else 0
    except OSError:
        return 0


def _confirm_claude_message(native_session_id: str, message: str, start: int) -> tuple[str, str]:
    deadline = time.monotonic() + CLAUDE_CONFIRM_TIMEOUT
    while time.monotonic() < deadline:
        path = _transcript(native_session_id)
        added = b""
        if path:
            with path.open("rb") as handle:
                handle.seek(start)
                added = handle.read()
        for line in added.splitlines():
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if not isinstance(record, dict):
                continue
            content = record.get("content")
            if not isinstance(content, str):
                continue
            if record.get("operation") == "enqueue" and content.strip() == message.strip():
                return SUBMITTED, ""
            if record.get("type") == "system" and content.startswith("Held peer message"):
                return UNKNOWN, "Claude is holding it for the user's approval"
        time.sleep(0.1)
    return UNKNOWN, "its transcript does not show the message"
