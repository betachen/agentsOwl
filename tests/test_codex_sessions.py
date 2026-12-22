"""How AgentsOwl starts Codex and learns which conversation is open."""

from __future__ import annotations

import fcntl
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agents_owl.cli import (
    build_parser, codex_has_background_work, initialize_pair, pair_native_session_id, replay_idle_codex_runtime,
)
from agents_owl.providers import codex_args, codex_process_holds
from agents_owl.session_manager import SessionManagerError

NEW = ["--no-daemon", "--profile", "agents-owl"]


class CodexSessionTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home = self.root / "codex-home"
        self.profile = self.home / "agents-owl.config.toml"
        self.repo, self.state = self.root / "repo", self.root / "state"
        self.repo.mkdir()
        environment = patch.dict(os.environ, {"CODEX_HOME": str(self.home)})
        environment.start()
        self.addCleanup(environment.stop)

    def hold(self, native_id: str):
        path = self.home / "thread-writer-locks" / f"{native_id}.lock"
        path.parent.mkdir(parents=True, exist_ok=True)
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

    def test_conversation_open_elsewhere_is_not_started_a_second_time(self) -> None:
        handle = self.hold("thread-1")
        with self.assertRaisesRegex(SessionManagerError, "codex app-server daemon stop"):
            codex_args("thread-1")
        self.assertEqual(codex_args("thread-2"), ["resume", "thread-2", *NEW])
        handle.close()
        self.assertEqual(codex_args("thread-1"), ["resume", "thread-1", *NEW])

    def test_only_the_process_that_has_the_conversation_open_holds_it(self) -> None:
        handle = self.hold("thread-1")
        self.assertTrue(codex_process_holds(os.getpid(), "thread-1"))
        self.assertFalse(codex_process_holds(os.getpid(), "thread-2"))
        self.assertFalse(codex_process_holds(self.tui(""), "thread-1"))
        handle.close()
        self.assertFalse(codex_process_holds(os.getpid(), "thread-1"))
        self.assertFalse(codex_process_holds(999999999, "thread-1"))

    def test_profile_is_created_once_and_keeps_what_codex_saves_in_it(self) -> None:
        self.assertEqual(codex_args(), NEW)
        text = self.profile.read_text(encoding="utf-8")
        self.assertIn("thread_unload_delay_secs = 0\n", text)
        [command] = [line for line in text.splitlines() if line.startswith("command = ")]
        self.assertTrue(json.loads(command.removeprefix("command = ")).endswith("/bin/agents-owl codex-session"))
        changed = 'model = "chosen"\n' + text + '\n[hooks.state."x"]\ntrusted_hash = "sha256:1"\n'
        self.profile.write_text(changed, encoding="utf-8")
        self.assertEqual(codex_args(), NEW)
        self.assertEqual(self.profile.read_text(encoding="utf-8"), changed)

    def test_profile_without_the_required_settings_is_reported_not_replaced(self) -> None:
        codex_args()
        broken = self.profile.read_text(encoding="utf-8").replace("delay_secs = 0", "delay_secs = 60")
        self.profile.write_text(broken, encoding="utf-8")
        with self.assertRaisesRegex(SessionManagerError, "thread_unload_delay_secs = 0"):
            codex_args()
        self.assertEqual(self.profile.read_text(encoding="utf-8"), broken)

    def run_hook(self, environment: dict[str, str], **payload: object) -> str:
        args = build_parser().parse_args(["codex-session"])
        with patch.dict(os.environ, environment), patch("sys.stdin", io.StringIO(json.dumps(payload))), patch(
            "sys.stdout", new_callable=io.StringIO
        ) as output:
            args.func(args)
        return output.getvalue()

    def test_first_message_of_each_conversation_updates_the_binding(self) -> None:
        root = initialize_pair(self.repo, self.state, "demo")
        bindings = root / "native-sessions.json"
        bindings.write_text(json.dumps({"worker": {"provider": "claude", "native_session_id": "w"}}), encoding="utf-8")
        argv = ["--repo", str(self.repo), "--state-home", str(self.state), "session", "demo", "peer"]
        with patch("agents_owl.cli.launch_runtime") as launch:
            args = build_parser().parse_args(argv)
            args.func(args)
        environment = launch.call_args.args[3]
        for source, native_id in (("startup", "one"), ("clear", "two"), ("resume", "one")):
            with self.subTest(source=source):
                # Codex would add any output to the conversation.
                self.assertEqual(
                    self.run_hook(environment, source=source, session_id=native_id, transcript_path="/rollout"), "",
                )
                self.assertEqual(pair_native_session_id(self.state, "demo", "peer"), native_id)
        self.assertEqual(pair_native_session_id(self.state, "demo", "worker"), "w")

    def test_hook_ignores_conversations_it_must_not_bind(self) -> None:
        root = initialize_pair(self.repo, self.state, "demo")
        other = initialize_pair(self.repo, self.state, "other")
        (other / "native-sessions.json").write_text(
            json.dumps({"peer": {"provider": "codex", "native_session_id": "owned"}}), encoding="utf-8",
        )
        bindings = root / "native-sessions.json"
        environment = {"AGENTS_OWL_BINDINGS": str(bindings), "AGENTS_OWL_BINDING_KEY": "peer"}
        self.run_hook(environment, session_id="owned", transcript_path="/rollout")
        self.run_hook(environment, session_id="temporary", transcript_path=None)
        self.run_hook(environment, session_id=None, transcript_path="/rollout")
        self.run_hook({}, session_id="unmanaged", transcript_path="/rollout")
        self.assertFalse(bindings.exists())

    def test_selecting_a_codex_that_was_cleared_attaches_without_restarting_it(self) -> None:
        root = initialize_pair(self.repo, self.state, "demo")
        (root / "native-sessions.json").write_text(
            json.dumps({"peer": {"provider": "codex", "native_session_id": "left"}}), encoding="utf-8",
        )
        args = build_parser().parse_args(["--repo", str(self.repo), "--state-home", str(self.state), "r"])
        with patch("agents_owl.cli.sys.stdin.isatty", return_value=True), patch(
            "agents_owl.cli.sys.stdout.isatty", return_value=True
        ), patch("builtins.input", return_value="1"), patch(
            "agents_owl.cli.runtime_state", return_value="running"
        ), patch("agents_owl.cli._runtime_agent_pid", return_value=os.getpid()), patch(
            "agents_owl.cli.codex_rollout_is_idle", return_value=True
        ), patch("agents_owl.cli.replay_idle_codex_runtime") as replay, patch(
            "agents_owl.cli.attach_runtime"
        ) as attach:
            args.func(args)
        replay.assert_not_called()
        attach.assert_called_once()

    def test_background_command_prevents_restart_but_helper_does_not(self) -> None:
        child = (
            "child = subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.read()'], "
            "stdin=subprocess.PIPE, start_new_session={})"
        )
        self.assertFalse(codex_has_background_work(self.tui(child.format(False))))
        busy = self.tui(child.format(True))
        self.assertTrue(codex_has_background_work(busy))
        with patch("agents_owl.cli._runtime_agent_pid", return_value=busy), patch(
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
