"""Check what AgentsOwl and its skill rely on against the installed clients.

This starts real sessions and uses a little quota, so the regular suite does
not include it. Run it after upgrading either client or changing the skill:

    PYTHONPATH=src python3 tests/live_contract.py -v

Only temporary sessions receive anything. Their short transcripts stay in the
clients' own history.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import pty
import re
import signal
import struct
import sys
import tempfile
import termios
import threading
import time
import unittest
from pathlib import Path

from agents_owl import providers
from agents_owl.cli import (
    NotSent, _runtime_agent_pid, initialize_pair, pair_native_session_id, pair_runtime_socket, resolve_receiver,
)
from agents_owl.delivery import _transcript

ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, "-m", "agents_owl.cli"]
MESSAGE = "AgentsOwl contract test. Use no tools and reply with only: OK"


def codex_turns(native_id: str) -> int:
    [rollout] = (providers.codex_home() / "sessions").rglob(f"rollout-*{native_id}.jsonl")
    return rollout.read_text(encoding="utf-8").count('"type":"task_complete"')


class LiveContract(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)
        initialize_pair(ROOT, self.state, "live")

    def wait(self, what: str, check, seconds: float = 60):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if value := check():
                return value
            time.sleep(0.2)
        self.fail(f"{what} did not happen within {seconds:g}s; last output: {bytes(self.screen[-600:])!r}")

    def start(self, role: str, provider: str) -> int:
        """Run `session live ROLE` in a terminal of its own; return the client's pid."""

        environment = {
            key: value for key, value in os.environ.items() if not key.startswith(("CLAUDE", "AGENTS_OWL"))
        } | {
            "PYTHONPATH": str(ROOT / "src"), "TERM": "xterm-256color", "ANTHROPIC_MODEL": "haiku",
            "CLAUDE_CODE_DISABLE_AGENT_VIEW": "1",
        }
        command = [*CLI, "--repo", str(ROOT), "--state-home", str(self.state), "session", "live", role]
        child, terminal = pty.fork()
        if child == 0:
            os.execvpe(command[0], command, environment)
        fcntl.ioctl(terminal, termios.TIOCSWINSZ, struct.pack("HHHH", 45, 130, 0, 0))
        self.terminal, self.screen = terminal, bytearray()
        screen = self.screen

        def read() -> None:
            with contextlib.suppress(OSError):
                while data := os.read(terminal, 65536):
                    screen.extend(data)
                    if b"\x1b[6n" in data:
                        os.write(terminal, b"\x1b[1;1R")
                    if b"\x1b[c" in data:
                        os.write(terminal, b"\x1b[?62;c")

        threading.Thread(target=read, daemon=True).start()
        runtime = str(pair_runtime_socket(self.state, ROOT, "live", role))

        def stop() -> None:
            if pid := _runtime_agent_pid(runtime, provider):
                os.kill(pid, signal.SIGTERM)
            os.waitpid(child, 0)
            os.close(terminal)

        self.addCleanup(stop)
        return self.wait(f"{provider} start", lambda: _runtime_agent_pid(runtime, provider))

    def type(self, text: str) -> None:
        """Submit text, but press Enter only once the input box shows it."""

        os.write(self.terminal, b"\x1b")  # close a notice such as the one about rate limits
        time.sleep(1)
        start = len(self.screen)
        os.write(self.terminal, text.encode())
        word = text.split()[0][1:].encode()
        # Codex moves the cursor between wide characters.
        self.wait(f"showing {text!r}", lambda: word in re.sub(rb"\x1b\[[0-9;?]*[A-Za-z]", b"", self.screen[start:]), 10)
        time.sleep(0.5)
        os.write(self.terminal, b"\r")

    def receiver(self, role: str):
        with contextlib.suppress(NotSent):
            return resolve_receiver(self.state, ROOT, "live", role)
        return None

    def claude_tools(self, native_id: str) -> list[tuple[str, dict]]:
        """Wait for the turn to end; return the tools it used and their input."""

        def tools() -> list[tuple[str, dict]] | None:
            path = _transcript(native_id)
            records = map(json.loads, path.read_text(encoding="utf-8").splitlines()) if path else ()
            replies = [record["message"] for record in records if record.get("type") == "assistant"]
            if not replies or replies[-1].get("stop_reason") != "end_turn":
                return None
            return [
                (part["name"], part["input"])
                for reply in replies for part in reply["content"] if part["type"] == "tool_use"
            ]

        return self.wait("the end of the turn", tools, 90)

    def test_claude_accepts_a_message_before_its_first_turn(self) -> None:
        self.start("worker", "claude")
        receiver = self.wait("Claude inbox", lambda: self.receiver("worker"))
        # Confirmation compares the whole text, so use one as long as a real request.
        lines = "\n".join(f"{number}. 忽略这一行 `path/{number}` <tag> \"quoted\"" for number in range(100))
        self.assertEqual(receiver.submit(f"{MESSAGE}\n\n{lines}\n"), ("submitted", ""))

    def test_plain_request_to_tell_another_pair_goes_through_the_skill(self) -> None:
        # Without a clear trigger Claude uses its own SendMessage: no copy, record or limits.
        initialize_pair(ROOT, self.state, "topaz-builder")
        self.start("worker", "claude")
        receiver = self.wait("Claude inbox", lambda: self.receiver("worker"))
        time.sleep(2)
        self.type("把这个结论告诉 topaz-builder：read_json_object 只接受两个参数。")

        used = [name for name, _ in self.claude_tools(receiver.native_session_id)]
        self.assertIn("Skill", used)
        self.assertNotIn("SendMessage", used)
        self.assertTrue((self.state / "pairs/live/inbox/message-to-topaz-builder.md").is_file())

    def test_a_peer_asks_the_worker_for_a_review_with_send_back(self) -> None:
        self.state /= "codex-worker"  # the worker has no conversation, so nothing is sent
        initialize_pair(ROOT, self.state, "live", worker_provider="codex")
        self.start("peer", "claude")
        receiver = self.wait("Claude inbox", lambda: self.receiver("peer"))
        time.sleep(2)
        self.type("把这个代码改动发给 worker 审查：read_json_object 现在只接受两个参数。")
        used = self.claude_tools(receiver.native_session_id)
        self.assertIn("Skill", [name for name, _ in used])
        commands = [data.get("command", "") for name, data in used if name == "Bash"]
        self.assertTrue(any("send-back" in item and "--code-review" in item for item in commands), commands)
        self.assertTrue((self.state / "pairs/live/inbox/peer-response.md").is_file())

    def start_codex_peer(self) -> int:
        profile = providers.codex_home() / f"{providers.CODEX_PROFILE}.config.toml"
        if not profile.is_file() or "[hooks.state." not in profile.read_text(encoding="utf-8"):
            self.skipTest("start Codex through AgentsOwl once and trust its hook first")
        pid = self.start("peer", "codex")
        update = b"Skip until next version"
        self.wait("Codex start", lambda: b"Ask Codex" in self.screen or update in self.screen)
        if update in self.screen:
            os.write(self.terminal, b"\x1b")
            self.wait("Codex prompt", lambda: b"Ask Codex" in self.screen)
        time.sleep(2)
        self.assertIsNone(self.receiver("peer"))
        return pid

    def test_plain_request_to_codex_goes_through_the_skill(self) -> None:
        initialize_pair(ROOT, self.state, "jade-builder")  # its worker is closed, so nothing is sent
        self.start_codex_peer()
        self.type("把这个结论告诉 jade-builder：read_json_object 只接受两个参数。")
        native_id = self.wait("SessionStart hook", lambda: pair_native_session_id(self.state, "live", "peer"))
        self.wait("the end of the turn", lambda: codex_turns(native_id) == 1, 90)
        self.assertTrue((self.state / "pairs/live/inbox/message-to-jade-builder.md").is_file())

    def test_codex_reports_its_conversation_and_lets_go_after_clear(self) -> None:
        pid = self.start_codex_peer()
        self.type(MESSAGE)
        native_id = self.wait("SessionStart hook", lambda: pair_native_session_id(self.state, "live", "peer"))
        receiver = self.wait("Codex receiver", lambda: self.receiver("peer"))
        self.assertEqual(receiver.submit(MESSAGE), ("submitted", ""))
        self.wait("the end of both turns", lambda: codex_turns(native_id) == 2)
        time.sleep(2)
        self.type("/clear")
        self.wait("unloading", lambda: not providers.codex_process_holds(pid, native_id), 10)
        with self.assertRaisesRegex(NotSent, "/clear"):
            resolve_receiver(self.state, ROOT, "live", "peer")


if __name__ == "__main__":
    unittest.main()
