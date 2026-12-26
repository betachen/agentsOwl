"""Disconnect-safe dtach runtimes that hold the provider TUIs."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import stat
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from .runtime_redraw import attach_with_redraw
from .unseen_mark import watch_for_unseen_result


class SessionManagerError(RuntimeError):
    """Raised for a user-facing session management failure."""


def require_dtach() -> list[str]:
    if shutil.which("dtach") is None:
        raise SessionManagerError(
            "dtach is required for disconnect-safe sessions; install it with: sudo apt install dtach"
        )
    return ["dtach"]


def runtime_state(runtime_socket: str | None) -> str:
    if not runtime_socket:
        return "exited"
    path = Path(runtime_socket)
    try:
        mode = path.stat().st_mode
    except FileNotFoundError:
        return "exited"
    except OSError:
        return "orphaned"
    if not stat.S_ISSOCK(mode):
        return "orphaned"
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    probe.settimeout(0.2)
    try:
        probe.connect(str(path))
    except OSError:
        return "orphaned"
    finally:
        probe.close()
    return "running"


def make_runtime_socket(
    state_home: Path,
    repo: Path,
    name: str,
    role: str,
    discriminator: str,
) -> Path:
    digest = hashlib.sha256(f"{repo.resolve()}:{name}:{role}:{discriminator}".encode()).hexdigest()[:20]
    path = state_home.resolve() / "runtimes" / f"{digest}.sock"
    if len(os.fsencode(path)) >= 104:
        raise SessionManagerError(
            f"runtime socket path is too long for a Unix socket: {path}; choose a shorter --state-home"
        )
    return path


def _prepare_runtime_socket(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    state = runtime_state(str(path))
    if state == "running":
        raise SessionManagerError(f"runtime is already running: {path}")
    if not path.exists():
        return
    if not stat.S_ISSOCK(path.stat().st_mode):
        raise SessionManagerError(f"refusing to replace non-socket runtime path: {path}")
    path.unlink()


def launch_runtime(
    runtime_socket: Path,
    repo: Path,
    command: list[str],
    environment: dict[str, str],
    *,
    remove_environment: tuple[str, ...] = (),
) -> None:
    dtach = require_dtach()
    _prepare_runtime_socket(runtime_socket)
    selected_environment = os.environ.copy()
    for name in remove_environment:
        selected_environment.pop(name, None)
    selected_environment.update(environment)
    argv = [*dtach, "-c", str(runtime_socket), "-z", "-r", "winch", *command]
    try:
        watch_for_unseen_result(attaching=False)  # skipped by ff -n
        os.chdir(repo)
        os.execvpe(argv[0], argv, selected_environment)
    except OSError as exc:
        raise SessionManagerError(f"could not start protected runtime: {exc}") from exc


def attach_runtime(runtime_socket: str, provider: str) -> None:
    if runtime_state(runtime_socket) != "running":
        raise SessionManagerError(f"runtime is not running: {runtime_socket}")
    dtach = require_dtach()
    # Ctrl+L makes Codex forget the conversation on its screen. Without it, Codex
    # draws the conversation again when the size changes, as it does below.
    redraw = "winch" if provider == "codex" else "ctrl_l"
    argv = [*dtach, "-a", runtime_socket, "-z", "-r", redraw]
    try:
        watch_for_unseen_result(attaching=True)  # skipped by ff -n
        if os.isatty(0):
            attach_with_redraw(argv, runtime_socket)
        else:
            os.execvp(argv[0], argv)
    except OSError as exc:
        raise SessionManagerError(f"could not attach runtime {runtime_socket}: {exc}") from exc


def _atomic_json_write(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary_name = handle.name
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, path)
    finally:
        if temporary_name and os.path.exists(temporary_name):
            os.unlink(temporary_name)
