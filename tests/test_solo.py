from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agents_owl.cli import build_parser, solo_runtime_socket
from agents_owl.session_manager import SessionManagerError, launch_runtime


class SoloTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.work = self.root / "project" / "subdir"
        self.work.mkdir(parents=True)
        (self.work.parent / ".git").mkdir()
        self.state = self.root / "state"
        self.claude_home = self.root / "claude-home"
        self.codex_home = self.root / "codex-home"
        environment = patch.dict(
            os.environ,
            {"CLAUDE_CONFIG_DIR": str(self.claude_home), "CODEX_HOME": str(self.codex_home)},
        )
        environment.start()
        self.addCleanup(environment.stop)

    def args(self, provider: str = "claude", *options: str):
        return build_parser().parse_args([
            "--state-home", str(self.state), "solo", provider, *options,
        ])

    def test_fresh_solo_uses_exact_cwd_and_no_collaboration_context(self) -> None:
        inherited = {
            "AGENTS_OWL_REPO": "/old/project",
            "AGENTS_OWL_MANAGED_SESSION": "1",
            "AGENTS_OWL_ROLE": "peer",
            "AGENTS_OWL_TOPIC": "old topic",
            "AGENTS_OWL_WORKER_CMD": "claude --resume old-session",
        }
        for provider in ("claude", "codex"):
            with self.subTest(provider=provider), patch.dict(os.environ, inherited), patch(
                "agents_owl.cli.Path.cwd", return_value=self.work
            ), patch("agents_owl.cli.project_config", side_effect=AssertionError("read project config")), patch(
                "agents_owl.cli.launch_runtime"
            ) as launch:
                args = self.args(provider)
                args.func(args)
            runtime_socket, cwd, command, environment = launch.call_args.args
            self.assertEqual(cwd, self.work)
            self.assertEqual(command[0], provider)
            self.assertEqual(environment.pop("PWD"), str(self.work))
            # Codex needs a place to record its conversation, not a pair or role.
            self.assertEqual(
                set(environment), {"AGENTS_OWL_BINDINGS", "AGENTS_OWL_BINDING_KEY"} if provider == "codex" else set(),
            )
            self.assertEqual(runtime_socket.parent, self.state / "runtimes")
            self.assertTrue(set(inherited).issubset(launch.call_args.kwargs["remove_environment"]))
        self.assertEqual(list(self.work.iterdir()), [])
        self.assertFalse((self.state / "pairs").exists())
        self.assertFalse((self.state / "sessions").exists())

    def test_repeat_command_reconnects_without_launching_another_agent(self) -> None:
        args = self.args("codex", "--name", "quick task")
        with patch("agents_owl.cli.Path.cwd", return_value=self.work), patch(
            "agents_owl.cli.runtime_state", return_value="exited"
        ), patch("agents_owl.cli.launch_runtime") as launch:
            args.func(args)
        runtime_socket = launch.call_args.args[0]
        with patch("agents_owl.cli.Path.cwd", return_value=self.work), patch(
            "agents_owl.cli.runtime_state", return_value="running"
        ), patch("agents_owl.cli.attach_runtime") as attach, patch(
            "agents_owl.cli.launch_runtime"
        ) as launch:
            args.func(args)
        attach.assert_called_once_with(str(runtime_socket), "codex")
        launch.assert_not_called()

    def launched_command(self, provider: str, *options: str) -> list[str]:
        args = self.args(provider, *options)
        with patch("agents_owl.cli.Path.cwd", return_value=self.work), patch(
            "agents_owl.cli.launch_runtime"
        ) as launch:
            args.func(args)
        return launch.call_args.args[2]

    def test_restarted_claude_solo_resumes_the_same_conversation(self) -> None:
        first = self.launched_command("claude")
        self.assertEqual(first[:2], ["claude", "--session-id"])
        native_id = first[2]
        self.assertEqual(first[3:], ["--name", "solo default"])

        transcript = self.claude_home / "projects" / "-work" / f"{native_id}.jsonl"
        transcript.parent.mkdir(parents=True)
        transcript.write_text("{}\n", encoding="utf-8")
        self.assertEqual(self.launched_command("claude"), ["claude", "--resume", native_id])

        other = self.launched_command("claude", "--name", "other")
        self.assertNotEqual(other[2], native_id)
        fresh = self.launched_command("claude", "--fresh")
        self.assertEqual(fresh[1], "--session-id")
        self.assertNotEqual(fresh[2], native_id)

    def test_restarted_codex_solo_resumes_the_same_thread(self) -> None:
        new = ["codex", "--no-daemon", "--profile", "agents-owl"]
        self.assertEqual(self.launched_command("codex"), new)
        rollout = self.codex_home / "sessions" / "2026" / "01" / "rollout-codex-thread.jsonl"
        rollout.parent.mkdir(parents=True)
        rollout.write_text(json.dumps({"payload": {"session_id": "codex-thread"}}) + "\n{}\n", encoding="utf-8")
        (self.state / "solo").mkdir(parents=True)
        (self.state / "solo" / "native-sessions.json").write_text(json.dumps({
            f"{self.work}::codex::default": {"provider": "codex", "native_session_id": "codex-thread"},
        }), encoding="utf-8")
        self.assertEqual(self.launched_command("codex"), ["codex", "resume", "codex-thread", *new[1:]])
        self.assertEqual(self.launched_command("codex", "--fresh"), new)

    def solo(self, *options: str, running=(), answer=None, terminal: bool = True):
        """Run `solo` without a provider and report what it opened and offered."""

        sockets = {str(solo_runtime_socket(self.state, self.work, *slot)) for slot in running}
        offered = []

        def answer_pick(lines, columns, hint):
            offered.extend(line.split()[1:] for line in lines(0, "agent")[1:])
            self.assertEqual(len(columns), len(offered))
            return answer

        args = build_parser().parse_args(["--state-home", str(self.state), "solo", *options])
        with patch("agents_owl.cli.Path.cwd", return_value=self.work), patch(
            "agents_owl.cli.runtime_state", side_effect=lambda path: "running" if path in sockets else "exited"
        ), patch("agents_owl.cli.can_pick", return_value=terminal), patch(
            "agents_owl.cli.pick", side_effect=answer_pick
        ), patch("agents_owl.cli.attach_runtime") as attach, patch("agents_owl.cli.launch_runtime") as launch:
            args.func(args)
        return (attach.call_args.args[0] if attach.called else launch.call_args.args[2]), offered

    def record(self, provider: str, name: str = "default", directory: Path | None = None) -> str:
        """Record a finished conversation the way both clients leave it behind."""

        native_id = f"{provider}-{name}"
        if provider == "claude":
            transcript = self.claude_home / "projects" / "-work" / f"{native_id}.jsonl"
        else:
            transcript = self.codex_home / "sessions" / f"rollout-{native_id}.jsonl"
        transcript.parent.mkdir(parents=True, exist_ok=True)
        transcript.write_text(json.dumps({"payload": {"session_id": native_id}}) + "\n{}\n", encoding="utf-8")
        path = self.state / "solo" / "native-sessions.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        bindings = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        bindings[f"{directory or self.work}::{provider}::{name}"] = {
            "provider": provider, "native_session_id": native_id,
        }
        path.write_text(json.dumps(bindings), encoding="utf-8")
        return native_id

    def test_without_provider_the_only_running_session_is_attached(self) -> None:
        self.record("claude")  # exited: a running session comes first
        # Not recorded: Codex does that only with the first message.
        opened, offered = self.solo(running=[("codex", "default")])
        self.assertEqual(opened, str(solo_runtime_socket(self.state, self.work, "codex", "default")))
        self.assertEqual(offered, [])

    def test_without_provider_the_only_conversation_is_resumed(self) -> None:
        self.record("codex", directory=self.work.parent)  # another directory does not count
        native_id = self.record("claude", "quick-fix")
        for options in ((), ("--name", "quick-fix")):
            with self.subTest(options=options):
                self.assertEqual(self.solo(*options), (["claude", "--resume", native_id], []))

    def test_without_provider_the_user_chooses_between_several(self) -> None:
        for slot in (("codex", "default"), ("claude", "a"), ("claude", "default")):
            self.record(*slot)
        running = [("claude", "default"), ("codex", "default")]
        opened, offered = self.solo(running=running, answer=(1, "agent"))
        self.assertEqual(offered, [["claude", "default", "running"], ["codex", "default", "running"]])
        self.assertEqual(opened, str(solo_runtime_socket(self.state, self.work, "codex", "default")))

        opened, offered = self.solo(answer=(1, "agent"))
        self.assertEqual(
            offered, [["claude", "default", "exited"], ["claude", "a", "exited"], ["codex", "default", "exited"]]
        )
        self.assertEqual(opened, ["claude", "--resume", "claude-a"])

    def test_without_provider_an_unused_directory_offers_both_agents(self) -> None:
        # Recorded, but closed before anything was said: nothing to resume.
        self.launched_command("claude")
        opened, offered = self.solo(answer=(1, "agent"))
        self.assertEqual(offered, [["claude", "default", "new"], ["codex", "default", "new"]])
        self.assertEqual(opened[0], "codex")
        opened, offered = self.solo("--name", "idea", answer=(0, "agent"))
        self.assertEqual(offered, [["claude", "idea", "new"], ["codex", "idea", "new"]])
        self.assertEqual(opened[-2:], ["--name", "solo idea"])

    def test_without_provider_nothing_starts_unless_the_user_chose(self) -> None:
        with self.assertRaises(SystemExit) as quit_list:
            self.solo(answer=None)
        self.assertEqual(quit_list.exception.code, 0)
        with self.assertRaisesRegex(SessionManagerError, r"no solo session .* solo claude\|codex"):
            self.solo(terminal=False)
        self.record("claude")
        self.record("codex")
        with self.assertRaisesRegex(SessionManagerError, "several solo sessions"):
            self.solo(terminal=False)
        self.assertFalse((self.state / "runtimes").exists())

    def test_directory_provider_and_name_have_independent_runtimes(self) -> None:
        sockets = []
        for directory, provider, name in (
            (self.work, "claude", "default"),
            (self.work.parent, "claude", "default"),
            (self.work, "codex", "default"),
            (self.work, "claude", "another-task"),
        ):
            with patch("agents_owl.cli.Path.cwd", return_value=directory), patch(
                "agents_owl.cli.launch_runtime"
            ) as launch:
                args = self.args(provider, "--name", name)
                args.func(args)
            sockets.append(launch.call_args.args[0])
        self.assertEqual(len(set(sockets)), 4)

    def test_explicit_repo_override_is_honored(self) -> None:
        args = build_parser().parse_args([
            "--state-home", str(self.state), "--repo", str(self.work), "solo", "claude",
        ])
        with patch("agents_owl.cli.launch_runtime") as launch:
            args.func(args)
        self.assertEqual(launch.call_args.args[1], self.work)

    def test_empty_name_does_not_start_runtime(self) -> None:
        args = self.args("claude", "--name", " ")
        with patch("agents_owl.cli.launch_runtime") as launch, self.assertRaisesRegex(
            SessionManagerError, "name must not be empty"
        ):
            args.func(args)
        launch.assert_not_called()

    def test_launch_removes_context_but_keeps_provider_environment(self) -> None:
        inherited = {"AGENTS_OWL_MANAGED_SESSION": "1", "AGENTS_OWL_ROLE": "worker", "TERM": "xterm"}
        with patch.dict(os.environ, inherited), patch(
            "agents_owl.session_manager.require_dtach", return_value=["dtach"]
        ), patch("agents_owl.session_manager.os.chdir"), patch(
            "agents_owl.session_manager.os.execvpe"
        ) as execute:
            launch_runtime(
                self.state / "runtimes" / "solo.sock", self.work, ["claude"],
                {"PWD": str(self.work)},
                remove_environment=("AGENTS_OWL_MANAGED_SESSION", "AGENTS_OWL_ROLE"),
            )
        environment = execute.call_args.args[2]
        self.assertNotIn("AGENTS_OWL_MANAGED_SESSION", environment)
        self.assertNotIn("AGENTS_OWL_ROLE", environment)
        self.assertEqual(environment["TERM"], "xterm")
        self.assertEqual(environment["PWD"], str(self.work))


if __name__ == "__main__":
    unittest.main()
