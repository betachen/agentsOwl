"""Disconnect-safe dtach runtimes that hold the provider TUIs."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import socket
import stat
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from .runtime_redraw import attach_with_redraw


class SessionManagerError(RuntimeError):
    """Raised for a user-facing session management failure."""


def dtach_command() -> list[str]:
    return shlex.split(os.environ.get("AGENTS_OWL_DTACH_CMD", "dtach"))


def require_dtach() -> list[str]:
    command = dtach_command()
    if not command or shutil.which(command[0]) is None:
        raise SessionManagerError(
            "dtach is required for disconnect-safe sessions; install it with: sudo apt install dtach"
        )
    return command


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
        os.chdir(repo)
        os.execvpe(argv[0], argv, selected_environment)
    except OSError as exc:
        raise SessionManagerError(f"could not start protected runtime: {exc}") from exc


def attach_runtime(runtime_socket: str) -> None:
    if runtime_state(runtime_socket) != "running":
        raise SessionManagerError(f"runtime is not running: {runtime_socket}")
    dtach = require_dtach()
    argv = [*dtach, "-a", runtime_socket, "-z", "-r", "ctrl_l"]
    try:
        if os.isatty(0):
            attach_with_redraw(argv, runtime_socket)
        else:
            os.execvp(argv[0], argv)
    except OSError as exc:
        raise SessionManagerError(f"could not attach runtime {runtime_socket}: {exc}") from exc


PASTE_ECHO_TIMEOUT = 5.0
_TERMINAL_CODES = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[\[(][0-9;?<>=]*[ -/]*[@-~]|\x1b.")


def inject_runtime(runtime_socket: str, prompt: str) -> bool:
    """Paste a prompt into a runtime and submit it once its input box shows it.

    Returns False without pressing Enter if the text does not appear. A
    permission dialog or a pager may be open then, where Enter could approve
    something that only the human may decide.
    """

    if runtime_state(runtime_socket) != "running":
        raise SessionManagerError(f"runtime is not running: {runtime_socket}")
    dtach = require_dtach()
    prompt = prompt.replace("\x1b", "")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as viewer:
        viewer.settimeout(0.1)
        viewer.connect(runtime_socket)
        # dtach 0.9 protocol: MSG_ATTACH subscribes this connection to the output.
        viewer.sendall(bytes((1, 0)) + bytes(8))
        # Bracketed paste keeps line breaks and digits from acting as key presses.
        _push_input(dtach, runtime_socket, f"\x1b[200~{prompt}\x1b[201~")
        if not _shows_pasted_text(viewer, prompt):
            return False
    _push_input(dtach, runtime_socket, "\r")
    return True


def _push_input(dtach: list[str], runtime_socket: str, text: str) -> None:
    try:
        subprocess.run(
            [*dtach, "-p", runtime_socket],
            input=text,
            text=True,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.strip() if exc.stderr else "unknown error"
        raise SessionManagerError(f"could not send input to runtime {runtime_socket}: {detail}") from exc


def _shows_pasted_text(viewer: socket.socket, prompt: str) -> bool:
    """Wait until the terminal draws the end of the prompt or its placeholder."""

    expected = (
        "".join(prompt.split())[-24:],
        f"+{prompt.count(chr(10))}lines]",  # Claude: [Pasted text #1 +12 lines]
        f"[PastedContent{len(prompt)}chars]",  # Codex: [Pasted Content 2809 chars]
    )
    output = b""
    deadline = time.monotonic() + PASTE_ECHO_TIMEOUT
    while time.monotonic() < deadline:
        try:
            data = viewer.recv(65536)
        except TimeoutError:
            continue
        if not data:
            return False
        output += data
        text = "".join(_TERMINAL_CODES.sub("", output.decode(errors="replace")).split())
        if any(item in text for item in expected):
            return True
    return False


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
