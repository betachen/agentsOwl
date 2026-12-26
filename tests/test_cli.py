from __future__ import annotations

import argparse
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agents_owl.cli import (
    archive_inbox,
    build_parser,
    choose_pair,
    command_sessions,
    command_session,
    codex_rollout_is_idle,
    initialize_pair,
    initialized_pairs,
    latest_artifacts,
    pair_native_session_id,
    pair_runtime_socket,
    pair_runtime_records,
    policy_text,
    project_config,
    recent_codex_context,
    read_json_object,
    validate_pair,
)
from agents_owl.session_manager import SessionManagerError


class AgentsOwlTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / "repo"
        self.state = self.root / "state"
        self.repo.mkdir()
        (self.repo / "AGENTS.md").write_text("project policy\n", encoding="utf-8")
        # Never touch the real Codex profile or conversations.
        environment = patch.dict(os.environ, {"CODEX_HOME": str(self.root / "codex-home")})
        environment.start()
        self.addCleanup(environment.stop)

    def test_pair_name_rejects_path_traversal(self) -> None:
        for value in ("../escape", "has space", "pair/name"):
            with self.subTest(value=value), self.assertRaises(SystemExit):
                validate_pair(value)

    def test_project_config_validates_policy_files(self) -> None:
        (self.repo / ".agents-owl.json").write_text(
            json.dumps({"policy_files": ["AGENTS.md"], "collaboration_note": "advisory"}),
            encoding="utf-8",
        )
        config = project_config(self.repo)
        self.assertEqual(config["policy_files"], ["AGENTS.md"])
        self.assertIn("advisory", config["collaboration_note"])

    def test_invalid_json_has_controlled_error(self) -> None:
        broken = self.root / "broken.json"
        broken.write_text("{", encoding="utf-8")
        with self.assertRaisesRegex(SystemExit, "invalid pair metadata"):
            read_json_object(broken, "pair metadata")

    def test_initialize_records_repository_and_policy(self) -> None:
        root = initialize_pair(self.repo, self.state, "demo")
        metadata = json.loads((root / "pair.json").read_text(encoding="utf-8"))
        self.assertEqual(metadata["repo"], str(self.repo))
        self.assertEqual(metadata["worker_provider"], "claude")
        self.assertEqual(metadata["policy_files"], ["AGENTS.md"])
        self.assertIn("not project governance authority", (root / "decisions.md").read_text(encoding="utf-8"))

    def test_pair_mode_persists_and_drives_both_roles(self) -> None:
        args = build_parser().parse_args([
            "--repo", str(self.repo), "--state-home", str(self.state),
            "init", "reverse", "--codex-worker",
        ])
        args.func(args)
        root = initialize_pair(self.repo, self.state, "reverse")
        metadata = json.loads((root / "pair.json").read_text(encoding="utf-8"))
        self.assertEqual(metadata["worker_provider"], "codex")
        records = pair_runtime_records(self.state, repo=self.repo, provider=None, role=None)
        self.assertEqual({record.role: record.provider for record in records}, {
            "worker": "codex", "peer": "claude",
        })
        with self.assertRaisesRegex(SystemExit, "already uses codex worker"):
            initialize_pair(self.repo, self.state, "reverse", worker_provider="claude")

    def test_reverse_pair_launches_codex_worker_and_claude_peer(self) -> None:
        initialize_pair(self.repo, self.state, "demo", worker_provider="codex")
        codex_home = self.root / "codex-home"
        claude_home = self.root / "claude-home"
        with patch.dict(os.environ, {
            "CODEX_HOME": str(codex_home), "CLAUDE_CONFIG_DIR": str(claude_home),
        }, clear=False), patch.dict(os.environ, {
        }, clear=False):
            worker, _ = self.pair_session("worker")
            peer, event = self.pair_session("peer")
        self.assertEqual(worker, "codex --no-daemon --profile agents-owl")
        self.assertTrue(peer.startswith("claude --session-id "))
        self.assertEqual(event["role"], "peer")

    def test_initialized_pairs_are_filtered_by_repository(self) -> None:
        other_repo = self.root / "other-repo"
        other_repo.mkdir()
        initialize_pair(self.repo, self.state, "current")
        initialize_pair(other_repo, self.state, "other")

        self.assertEqual(initialized_pairs(self.state, self.repo), [("current", self.repo)])
        self.assertEqual([pair for pair, _ in initialized_pairs(self.state)], ["current", "other"])

    def test_status_pair_is_optional_and_can_be_selected(self) -> None:
        initialize_pair(self.repo, self.state, "demo")
        parser = build_parser()
        self.assertIsNone(parser.parse_args(["status"]).pair)

        with patch("agents_owl.cli.can_pick", return_value=True), patch(
            "agents_owl.cli.pick", return_value=(0, "pair")
        ), patch(
            "agents_owl.cli.runtime_state", return_value="running"
        ):
            self.assertEqual(choose_pair(self.repo, self.state), "demo")
            with patch("agents_owl.cli.pick", return_value=None), self.assertRaises(SystemExit):
                choose_pair(self.repo, self.state)
        with patch("agents_owl.cli.can_pick", return_value=False), self.assertRaises(SessionManagerError):
            choose_pair(self.repo, self.state)

    def list_sessions(self, *arguments: str, terminal: bool = True) -> tuple[str, str]:
        """Return what `ff` printed and the table it offered; the first worker is chosen."""

        args = build_parser().parse_args(
            ["--repo", str(self.repo), "--state-home", str(self.state), *(arguments or ["sessions"])]
        )
        with patch("agents_owl.cli.can_pick", return_value=terminal), patch(
            "agents_owl.cli.pick", return_value=(0, "worker")
        ) as pick, patch("agents_owl.cli.runtime_state", return_value="running"), patch(
            "agents_owl.cli.attach_runtime"
        ) as self.attach, patch("sys.stdout", new_callable=io.StringIO) as output:
            args.func(args)
            offered = "\n".join(pick.call_args.args[0]()) if pick.called else ""
        return output.getvalue(), offered

    def test_a_project_without_pairs_offers_those_of_all_projects(self) -> None:
        other = self.root / "other"
        other.mkdir()
        initialize_pair(other, self.state, "elsewhere")
        for arguments in ((), ("i",)):
            with self.subTest(arguments=arguments):
                printed, offered = self.list_sessions(*arguments)
                self.assertEqual(printed, "no pairs in repo; showing all projects\n")
                self.assertRegex(offered, r"project\n  1  elsewhere .* other$")
                self.attach.assert_called_once_with(
                    str(pair_runtime_socket(self.state, other, "elsewhere", "worker")), "claude"
                )

        # Scripts and agents asked about this project only.
        self.assertEqual(self.list_sessions("sessions", "--no-select"), ("no pairs\n", ""))
        self.assertEqual(self.list_sessions(terminal=False), ("no pairs\n", ""))

        # One pair here is enough to stay here, even when a filter hides it.
        initialize_pair(self.repo, self.state, "here")
        printed, offered = self.list_sessions()
        self.assertEqual(printed, "")
        self.assertIn("here", offered)
        self.assertNotIn("elsewhere", offered)
        self.assertEqual(self.list_sessions("i", "--provider", "codex"), ("no pairs\n", ""))

    def test_without_any_pair_the_list_tells_how_to_create_one(self) -> None:
        hint = "no pairs\ncreate one with: agents-owl init PAIR\n"
        self.assertEqual(self.list_sessions(), (hint, ""))
        self.assertEqual(self.list_sessions("sessions", "--global"), (hint, ""))
        self.assertEqual(self.list_sessions(terminal=False), ("no pairs\n", ""))

    def test_worker_selector_attaches_a_running_fixed_pair(self) -> None:
        initialize_pair(self.repo, self.state, "demo")
        args = argparse.Namespace(
            repo=str(self.repo),
            state_home=str(self.state),
            global_scope=False,
            provider=None,
            role="worker",
            all=False,
            json=False,
            no_select=False,
        )
        expected_socket = str(pair_runtime_socket(self.state, self.repo, "demo", "worker"))
        with patch("agents_owl.cli.can_pick", return_value=True), patch(
            "agents_owl.cli.pick", return_value=(0, "worker")
        ), patch(
            "agents_owl.cli.runtime_state", return_value="running"
        ), patch("agents_owl.cli.attach_runtime") as attach:
            command_sessions(args)

        attach.assert_called_once_with(expected_socket, "claude")

    def test_peer_selector_attaches_codex_without_opening_transcript(self) -> None:
        initialize_pair(self.repo, self.state, "demo")
        args = argparse.Namespace(
            repo=str(self.repo),
            state_home=str(self.state),
            global_scope=False,
            provider=None,
            role="peer",
            all=False,
            json=False,
            no_select=False,
        )
        expected_socket = str(pair_runtime_socket(self.state, self.repo, "demo", "peer"))
        with patch("agents_owl.cli.can_pick", return_value=True), patch(
            "agents_owl.cli.pick", return_value=(0, "peer")
        ), patch(
            "agents_owl.cli.runtime_state", return_value="running"
        ), patch("agents_owl.cli.attach_runtime") as attach:
            command_sessions(args)

        attach.assert_called_once_with(expected_socket, "codex")

        # Naming the session instead of choosing it connects the same way.
        args = build_parser().parse_args(
            ["--repo", str(self.repo), "--state-home", str(self.state), "session", "demo", "peer"]
        )
        with patch("agents_owl.cli.runtime_state", return_value="running"), patch(
            "agents_owl.cli.attach_runtime"
        ) as attach:
            args.func(args)
        attach.assert_called_once_with(expected_socket, "codex")

    def test_reverse_peer_selector_attaches_claude_without_codex_replay(self) -> None:
        initialize_pair(self.repo, self.state, "reverse", worker_provider="codex")
        args = argparse.Namespace(
            repo=str(self.repo), state_home=str(self.state), global_scope=False,
            provider="claude", role="peer", all=False, json=False, no_select=False,
        )
        expected_socket = str(pair_runtime_socket(self.state, self.repo, "reverse", "peer"))
        with patch("agents_owl.cli.can_pick", return_value=True), patch(
            "agents_owl.cli.pick", return_value=(0, "peer")
        ), patch(
            "agents_owl.cli.runtime_state", return_value="running"
        ), patch("agents_owl.cli.codex_rollout_is_idle") as idle, patch(
            "agents_owl.cli.attach_runtime"
        ) as attach:
            command_sessions(args)
        idle.assert_not_called()
        attach.assert_called_once_with(expected_socket, "claude")

    def test_idle_peer_restarts_same_codex_session_to_replay_history(self) -> None:
        initialize_pair(self.repo, self.state, "demo")
        bindings = self.state / "pairs" / "demo" / "native-sessions.json"
        bindings.write_text(
            json.dumps({"peer": {"provider": "codex", "native_session_id": "thread-1"}}),
            encoding="utf-8",
        )
        args = argparse.Namespace(
            repo=str(self.repo),
            state_home=str(self.state),
            global_scope=False,
            provider=None,
            role="peer",
            all=False,
            json=False,
            no_select=False,
        )
        expected_socket = str(pair_runtime_socket(self.state, self.repo, "demo", "peer"))
        with patch("agents_owl.cli.can_pick", return_value=True), patch(
            "agents_owl.cli.pick", return_value=(0, "peer")
        ), patch(
            "agents_owl.cli.runtime_state", side_effect=["running", "running", "exited"]
        ), patch("agents_owl.cli.codex_rollout_is_idle", return_value=True), patch(
            "agents_owl.cli._runtime_agent_pid", return_value=1
        ), patch("agents_owl.cli.codex_process_holds", return_value=True), patch(
            "agents_owl.cli.replay_idle_codex_runtime", return_value=True
        ) as replay, patch("agents_owl.cli.command_session") as start, patch(
            "agents_owl.cli.attach_runtime"
        ) as attach:
            command_sessions(args)

        replay.assert_called_once_with(expected_socket)
        start.assert_called_once()
        attach.assert_not_called()

    def test_codex_idle_detection_ignores_resume_metadata_events(self) -> None:
        codex_home = self.root / "codex-home"
        rollout = codex_home / "sessions" / "2026" / "01" / "rollout-thread-1.jsonl"
        rollout.parent.mkdir(parents=True)
        rollout.write_text(
            "\n".join(
                (
                    json.dumps({"payload": {"session_id": "thread-1", "cwd": str(self.repo)}}),
                    json.dumps({"payload": {"type": "task_complete"}}),
                    json.dumps({"payload": {"type": "thread_settings_applied"}}),
                )
            )
            + "\n",
            encoding="utf-8",
        )
        with patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}):
            self.assertTrue(codex_rollout_is_idle("thread-1"))
            with rollout.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"payload": {"type": "task_started"}}) + "\n")
                handle.write(json.dumps({"payload": {"type": "thread_settings_applied"}}) + "\n")
            self.assertFalse(codex_rollout_is_idle("thread-1"))

    def test_recent_codex_context_keeps_latest_reply_and_limits_turns(self) -> None:
        codex_home = self.root / "codex-home"
        rollout = codex_home / "sessions" / "2026" / "01" / "rollout-thread-1.jsonl"
        rollout.parent.mkdir(parents=True)
        records = []
        for index in range(6):
            records.extend(
                (
                    {"payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": f"question-{index}"}]}},
                    {"payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": f"answer-{index}"}]}},
                )
            )
        rollout.write_text("\n".join(json.dumps(item) for item in records) + "\n", encoding="utf-8")
        with patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}):
            preview = recent_codex_context("thread-1", turns=4)
        self.assertNotIn("question-0", preview)
        self.assertIn("question-2", preview)
        self.assertIn("answer-5", preview)
        self.assertIn("Ctrl+T opens the full transcript", preview)

    def test_recent_pair_resume_previews_context_without_changing_session(self) -> None:
        root = initialize_pair(self.repo, self.state, "demo")
        native_id = "thread-1"
        (root / "native-sessions.json").write_text(
            json.dumps({"peer": {"provider": "codex", "native_session_id": native_id}}),
            encoding="utf-8",
        )
        codex_home = self.root / "codex-home"
        rollout = codex_home / "sessions" / "2026" / "01" / "rollout-thread-1.jsonl"
        rollout.parent.mkdir(parents=True)
        rollout.write_text(
            "\n".join(
                (
                    json.dumps({"payload": {"session_id": native_id, "cwd": str(self.repo)}}),
                    json.dumps({"payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "question"}]}}),
                    json.dumps({"payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "latest answer"}]}}),
                )
            )
            + "\n",
            encoding="utf-8",
        )
        args = argparse.Namespace(
            repo=str(self.repo), state_home=str(self.state), pair="demo", role="peer",
            command=None, fresh=False, recent_context=True,
        )
        with patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}), patch(
            "agents_owl.cli.runtime_state", return_value="exited"
        ), patch("agents_owl.cli.launch_runtime") as launch:
            command_session(args)
        startup = launch.call_args.args[2][-1]
        self.assertIn("codex resume thread-1 --no-daemon --profile agents-owl --no-alt-screen", startup)
        self.assertIn("latest answer", startup)

    def pair_session(self, role: str, *options: str) -> tuple[str, dict[str, object]]:
        args = build_parser().parse_args([
            "--repo", str(self.repo), "--state-home", str(self.state),
            "session", "demo", role, *options,
        ])
        with patch("agents_owl.cli.launch_runtime") as launch:
            args.func(args)
        startup = launch.call_args.args[2][-1]
        root = self.state / "pairs" / "demo"
        event = json.loads((root / "events.jsonl").read_text(encoding="utf-8").splitlines()[-1])
        return startup.split("; exec ", 1)[1], event

    def test_fixed_pair_exports_context_for_the_shared_skill(self) -> None:
        for role, output in (("worker", "worker-handoff.md"), ("peer", "peer-response.md")):
            with self.subTest(role=role):
                args = build_parser().parse_args([
                    "--repo", str(self.repo), "--state-home", str(self.state),
                    "session", "demo", role,
                ])
                homes = {"CLAUDE_CONFIG_DIR": str(self.root / "claude"), "CODEX_HOME": str(self.root / "codex")}
                with patch.dict(os.environ, homes), patch("agents_owl.cli.launch_runtime") as launch:
                    args.func(args)
                environment = launch.call_args.args[3]
                self.assertEqual(environment["AGENTS_OWL_PAIR"], "demo")
                self.assertEqual(environment["AGENTS_OWL_ROLE"], role)
                self.assertEqual(environment["AGENTS_OWL_REPO"], str(self.repo))
                self.assertEqual(environment["AGENTS_OWL_STATE_HOME"], str(self.state))
                self.assertEqual(
                    environment["AGENTS_OWL_DELIVERABLE"],
                    str(self.state / "pairs/demo/inbox" / output),
                )
                self.assertTrue((Path(environment["AGENTS_OWL_TOOL_ROOT"]) / "bin/agents-owl").is_file())
                self.assertNotIn("AGENTS_OWL_MANAGED_SESSION", environment)

    def test_restarted_claude_pair_resumes_the_same_native_session(self) -> None:
        claude_home = self.root / "claude-home"
        with patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(claude_home)}):
            first, event = self.pair_session("worker")
            native_id = event["native_session_id"]
            self.assertEqual(first, f"claude --session-id {native_id} --name owl-demo-worker")
            self.assertFalse(event["resumed"])

            # Exited before any message: no transcript, so reuse the id as a new session.
            again, _ = self.pair_session("worker")
            self.assertEqual(again, first)

            transcript = claude_home / "projects" / "-repo" / f"{native_id}.jsonl"
            transcript.parent.mkdir(parents=True)
            transcript.write_text("{}\n", encoding="utf-8")
            resumed, event = self.pair_session("worker")
            self.assertEqual(resumed, f"claude --resume {native_id}")
            self.assertTrue(event["resumed"])

            fresh, event = self.pair_session("worker", "--fresh")
            self.assertNotEqual(event["native_session_id"], native_id)
            self.assertIn("--session-id", fresh)

    def test_new_codex_pair_does_not_adopt_rollout_owned_by_another_pair(self) -> None:
        codex_home = self.root / "codex-home"
        old_root = initialize_pair(self.repo, self.state, "old")
        (old_root / "native-sessions.json").write_text(
            json.dumps(
                {"peer": {"provider": "codex", "native_session_id": "thread-old"}},
            ),
            encoding="utf-8",
        )
        rollout = codex_home / "sessions" / "2026" / "01" / "rollout-thread-old.jsonl"
        rollout.parent.mkdir(parents=True)
        rollout.write_text(
            json.dumps({"payload": {"session_id": "thread-old", "cwd": str(self.repo)}})
            + "\n{}\n",
            encoding="utf-8",
        )
        new_root = initialize_pair(self.repo, self.state, "new")
        (new_root / "native-sessions.json").write_text(
            json.dumps(
                {"peer": {"provider": "codex", "native_session_id": "thread-old"}},
            ),
            encoding="utf-8",
        )
        args = argparse.Namespace(
            repo=str(self.repo), state_home=str(self.state), pair="new", role="peer",
            command=None, fresh=False, recent_context=False,
        )
        with patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}, clear=False), patch(
            "agents_owl.cli.launch_runtime"
        ) as launch:
            command_session(args)
        startup = launch.call_args.args[2][-1]
        event = json.loads(
            (self.state / "pairs" / "new" / "events.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()[-1]
        )
        self.assertEqual(startup.split("; exec ", 1)[1], "codex --no-daemon --profile agents-owl")
        self.assertNotIn("native_session_id", event)

    def test_claude_pair_follows_clear_but_not_fork(self) -> None:
        config_dir = self.root / "claude"
        project = config_dir / "projects" / "repo"
        project.mkdir(parents=True)

        def transcript(native_id: str, timestamp: str, source: str = "", via: str = "") -> None:
            records = [{"type": "user", "timestamp": timestamp}]
            if source:
                records.insert(0, {
                    "type": "derived-from",
                    "sessions": [{"type": "claude_code_session", "id": source, "via": via}],
                })
            (project / f"{native_id}.jsonl").write_text(
                "".join(json.dumps(record) + "\n" for record in records), encoding="utf-8"
            )

        transcript("first", "2026-01-01T00:00:00.000Z")
        transcript("second", "2026-01-02T00:00:00.000Z", "first", "clear")
        transcript("third", "2026-01-03T00:00:00.000Z", "second", "clear")
        transcript("forked", "2026-01-04T00:00:00.000Z", "third", "fork")
        root = initialize_pair(self.repo, self.state, "demo")
        bindings = root / "native-sessions.json"
        bindings.write_text(json.dumps({
            "worker": {"provider": "claude", "native_session_id": "first"},
        }), encoding="utf-8")
        with patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(config_dir)}):
            command, _ = self.pair_session("worker")
        self.assertEqual(command, "claude --resume third")
        self.assertEqual(
            json.loads(bindings.read_text(encoding="utf-8"))["worker"]["native_session_id"], "third"
        )

    def test_only_the_pair_record_decides_which_agent_runs(self) -> None:
        overrides = {
            "AGENTS_OWL_WORKER_CMD": "codex resume other", "AGENTS_OWL_PEER_CMD": "my-agent",
            "CLAUDE_CONFIG_DIR": str(self.root / "claude"), "CODEX_HOME": str(self.root / "codex"),
        }
        with patch.dict(os.environ, overrides):
            worker, event = self.pair_session("worker")
            peer, _ = self.pair_session("peer")
        self.assertEqual(worker, f"claude --session-id {event['native_session_id']} --name owl-demo-worker")
        self.assertEqual(peer, "codex --no-daemon --profile agents-owl")
        with patch("sys.stderr"), self.assertRaises(SystemExit):
            build_parser().parse_args(["session", "demo", "worker", "--command", "codex resume other"])

    def test_archive_consumes_inbox_and_records_hash(self) -> None:
        root = initialize_pair(self.repo, self.state, "demo")
        inbox = root / "inbox" / "worker-handoff.md"
        inbox.write_text("handoff\n", encoding="utf-8")
        artifact = archive_inbox(root, "demo", "worker-handoff")
        self.assertFalse(inbox.exists())
        self.assertEqual(artifact.read_text(encoding="utf-8"), "handoff\n")
        event = json.loads((root / "events.jsonl").read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual(len(event["sha256"]), 64)
        self.assertEqual(latest_artifacts(root, "worker-handoff", 1), [artifact])

    def test_policy_text_uses_absolute_paths_and_note(self) -> None:
        metadata = {"policy_files": ["AGENTS.md"], "collaboration_note": "Human decides."}
        rendered = policy_text(self.repo, metadata)
        self.assertIn(str(self.repo / "AGENTS.md"), rendered)
        self.assertIn("Human decides.", rendered)


if __name__ == "__main__":
    unittest.main()
