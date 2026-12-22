"""How AgentsOwl starts Codex so that it can tell which conversation is open."""

from __future__ import annotations

import fcntl
import json
import os
import shlex
from pathlib import Path

from .session_manager import SessionManagerError

CODEX_PROFILE = "agents-owl"
_UNLOAD_SETTING = "thread_unload_delay_secs = 0"


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()


def codex_thread_is_held(native_session_id: str) -> bool:
    """Return whether any process has this Codex conversation open."""

    try:
        with (codex_home() / "thread-writer-locks" / f"{native_session_id}.lock").open("rb") as handle:
            fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError:
        return False
    return False


def codex_process_holds(pid: int, native_session_id: str) -> bool:
    """Return whether this Codex process has the conversation open.

    With the profile below, Codex lets go of a conversation as soon as the user
    leaves it through /clear, /new or /resume.
    """

    try:
        descriptors = list(Path(f"/proc/{pid}/fd").iterdir())
    except OSError:
        return False
    for descriptor in descriptors:
        try:
            target = descriptor.readlink()
        except OSError:
            continue
        if target.name == f"{native_session_id}.lock" and target.parent.name == "thread-writer-locks":
            return True
    return False


def codex_args(native_session_id: str | None = None) -> list[str]:
    """Return the arguments for a new or a resumed Codex conversation.

    --no-daemon keeps the conversation in the TUI's own process. In the shared
    daemon it would keep working after its TUI is gone, where AgentsOwl can
    neither see nor stop it. Codex started elsewhere is not affected.
    """

    if native_session_id and codex_thread_is_held(native_session_id):
        raise SessionManagerError(
            f"Codex conversation {native_session_id} is open in another process. Close it there first. "
            "If that is the shared Codex daemon, wait until its conversations are idle and run: "
            "codex app-server daemon stop"
        )
    _ensure_codex_profile()
    return [*(["resume", native_session_id] if native_session_id else []), "--no-daemon", "--profile", CODEX_PROFILE]


def _ensure_codex_profile() -> None:
    """Create the profile once. Codex stores the user's choices in it later."""

    executable = Path(__file__).resolve().parents[2] / "bin" / "agents-owl"
    command = f"command = {json.dumps(f'{shlex.quote(str(executable))} codex-session', ensure_ascii=False)}"
    path = codex_home() / f"{CODEX_PROFILE}.config.toml"
    try:
        lines = {line.strip() for line in path.read_text(encoding="utf-8").splitlines()}
    except FileNotFoundError:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "# Created once by AgentsOwl; only the Codex sessions it starts load this file.\n"
            "# Codex also saves the model chosen in those sessions and your trust in the hook here.\n\n"
            "# A conversation left through /clear must not keep answering messages unseen.\n"
            f"{_UNLOAD_SETTING}\n\n"
            "# Tells AgentsOwl which conversation is open.\n"
            "[[hooks.SessionStart]]\n[[hooks.SessionStart.hooks]]\n"
            f'type = "command"\n{command}\n',
            encoding="utf-8",
        )
        return
    except OSError as exc:
        raise SessionManagerError(f"could not read {path}: {exc}") from exc
    missing = [line for line in (_UNLOAD_SETTING, command) if line not in lines]
    if missing:
        raise SessionManagerError(
            f"{path} lacks settings AgentsOwl needs: {'; '.join(missing)}. "
            "Restore them, or remove the file to have it created again"
        )
