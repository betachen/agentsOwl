from __future__ import annotations

import fcntl
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from agents_owl.cli import codex_has_background_work, replay_idle_codex_runtime
from agents_owl.providers import CodexProvider, codex_daemon_args


class CodexDaemonTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        environment = patch.dict(os.environ, {"CODEX_HOME": str(self.root)})
        environment.start()
        self.addCleanup(environment.stop)

    def hold(self, native_id: str):
        path = self.root / "thread-writer-locks" / f"{native_id}.lock"
        path.parent.mkdir(exist_ok=True)
        handle = path.open("w")
        self.addCleanup(handle.close)
        fcntl.flock(handle, fcntl.LOCK_EX)
        return handle

    def tui(self, code: str) -> int:
        """Run a stand-in TUI that prints once its children or files are ready."""

        process = subprocess.Popen(
            [sys.executable, "-c", f"import subprocess, sys\n{code}\nprint('ready', flush=True)\nsys.stdin.read()"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        )

        def stop() -> None:
            process.communicate(timeout=10)

        self.addCleanup(stop)
        self.assertEqual(process.stdout.readline(), "ready\n")
        return process.pid

    def test_codex_runs_without_the_shared_daemon(self) -> None:
        self.assertEqual(codex_daemon_args(["codex"]), ["--no-daemon"])
        self.assertEqual(codex_daemon_args(["codex"], "thread-1"), ["--no-daemon"])
        self.assertEqual(
            CodexProvider(["codex"]).resume_command("thread-1"),
            ["codex", "resume", "thread-1", "--no-daemon"],
        )

    def test_explicit_server_choice_is_kept(self) -> None:
        for option in ("--no-daemon", "--remote", "--remote=unix://"):
            with self.subTest(option=option):
                self.assertEqual(codex_daemon_args(["codex", option]), [])

    def test_conversation_held_by_the_daemon_stays_reachable(self) -> None:
        handle = self.hold("thread-1")
        with redirect_stderr(io.StringIO()) as stderr:
            self.assertEqual(codex_daemon_args(["codex"], "thread-1"), [])
        self.assertIn("codex app-server daemon stop", stderr.getvalue())
        self.assertEqual(codex_daemon_args(["codex"], "thread-2"), ["--no-daemon"])
        handle.close()
        self.assertEqual(codex_daemon_args(["codex"], "thread-1"), ["--no-daemon"])

    def test_background_command_prevents_restart_but_helper_does_not(self) -> None:
        child = (
            "child = subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.read()'], "
            "stdin=subprocess.PIPE, start_new_session={})"
        )
        self.assertFalse(codex_has_background_work(self.tui(child.format(False))))
        busy = self.tui(child.format(True))
        self.assertTrue(codex_has_background_work(busy))
        with patch("agents_owl.cli._runtime_codex_pid", return_value=busy), patch(
            "agents_owl.cli.os.kill"
        ) as kill:
            self.assertFalse(replay_idle_codex_runtime("socket"))
        kill.assert_not_called()

    def test_working_subagent_prevents_restart(self) -> None:
        for event, expected in (("task_started", True), ("task_complete", False)):
            with self.subTest(event=event):
                rollout = self.root / f"rollout-{event}.jsonl"
                rollout.write_text(json.dumps({"payload": {"type": event}}) + "\n", encoding="utf-8")
                pid = self.tui(f"handle = open({str(rollout)!r}, 'a')")
                self.assertEqual(codex_has_background_work(pid), expected)


if __name__ == "__main__":
    unittest.main()
