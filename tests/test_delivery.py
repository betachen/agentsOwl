from __future__ import annotations

import contextlib
import io
import json
import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agents_owl.cli import build_parser, initialize_pair, pair_runtime_socket, queue_codex_prompt
from agents_owl.session_manager import SessionManagerError

THREAD = "01999999-1111-7222-8333-444444444444"
# Command, receiving role, inbox kind, and the pair mode in which Codex receives.
ROUTES = (
    ("send-peer", "peer", "worker-handoff", "claude"),
    ("send-back", "worker", "peer-response", "codex"),
)
# Messages observed from codex-cli 0.179.0.
USAGE_ERROR = "error: unexpected argument '--thread' found\n\nFor more information, try '--help'."
NO_ROLLOUT = (
    "Error: failed to queue session message: thread/queue/add failed: failed to read thread: "
    f"invalid thread-store request: no rollout found for thread id {THREAD} (code -32603)"
)


class DeliveryTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.calls = self.root / "codex-calls"
        environment = patch.dict(os.environ, {
            "PATH": f"{self.bin}:{os.environ['PATH']}", "CODEX_HOME": str(self.root / "codex-home"),
        })
        environment.start()
        self.addCleanup(environment.stop)
        for name, value in (("wait_for_codex_runtime", True), ("require_dtach", ["dtach"])):
            patcher = patch(f"agents_owl.cli.{name}", return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def fake_codex(self, body: str) -> None:
        """Install a codex that records the message as accepted, then runs body."""

        path = self.bin / "codex"
        path.write_text(f"#!/bin/sh\necho \"$3\" >> '{self.calls}'\n{body}\n", encoding="utf-8")
        path.chmod(0o755)

    def listen(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(server.close)
        server.bind(str(path))
        server.listen(16)
        return path

    def prepare(self, route: tuple[str, str, str, str], pair: str) -> tuple[Path, Path, Path]:
        _, role, kind, worker_provider = route
        # A Codex conversation belongs to one pair only, so isolate each case.
        self.state = self.root / f"state-{pair}"
        root = initialize_pair(self.repo, self.state, pair, worker_provider=worker_provider)
        (root / "native-sessions.json").write_text(
            json.dumps({role: {"provider": "codex", "native_session_id": THREAD}}), encoding="utf-8",
        )
        inbox = root / "inbox" / f"{kind}.md"
        inbox.write_text("material\n", encoding="utf-8")
        own = self.listen(pair_runtime_socket(self.state, self.repo, pair, role))
        self.calls.unlink(missing_ok=True)
        return root, inbox, own

    def send(self, route: tuple[str, str, str, str], pair: str, *extra: str, **pty_result: object):
        args = build_parser().parse_args([
            "--repo", str(self.repo), "--state-home", str(self.state), route[0], pair, *extra,
        ])
        output, error = io.StringIO(), None
        with patch("agents_owl.cli.inject_runtime", **{"return_value": True, **pty_result}) as pty, (
            contextlib.redirect_stdout(output)
        ):
            try:
                args.func(args)
            except SystemExit as exc:
                error = str(exc)
        return pty, output.getvalue(), error

    def events(self, root: Path) -> list[dict]:
        lines = (root / "events.jsonl").read_text(encoding="utf-8").splitlines()
        return [event for event in map(json.loads, lines) if event["event"].startswith("send-")]

    def queued(self) -> int:
        return len(self.calls.read_text(encoding="utf-8").splitlines()) if self.calls.exists() else 0

    def test_other_target_never_receives_through_the_pairs_codex_conversation(self) -> None:
        self.fake_codex("exit 0")
        other = self.listen(self.root / "other.sock")
        for index, route in enumerate(ROUTES):
            with self.subTest(command=route[0]):
                root, inbox, _ = self.prepare(route, f"other{index}")
                pty, output, error = self.send(route, f"other{index}", "--target", str(other))
                self.assertIsNone(error)
                self.assertEqual(self.queued(), 0)
                pty.assert_called_once()
                self.assertEqual(pty.call_args.args[0], str(other))
                [event] = self.events(root)
                self.assertEqual(
                    (event["event"], event["target"], event["transport"], event["status"]),
                    (route[0], str(other), "pty", "submitted"),
                )
                self.assertNotIn("native_session_id", event)
                self.assertIn("does not mean read or finished", output)
                self.assertFalse(inbox.exists())

    def test_code_review_uses_explicit_target_and_records_uncertain_outcome(self) -> None:
        route = ROUTES[0]
        self.fake_codex("exit 0")
        root, _, _ = self.prepare(route, "review")
        other = self.listen(self.root / "other.sock")
        pty, _, error = self.send(
            route, "review", "--target", str(other), "--code-review", "--focus", "Check retries",
            return_value=False,
        )
        self.assertIn("could not confirm", error or "")
        self.assertEqual(self.queued(), 0)
        pty.assert_called_once()
        target, prompt = pty.call_args.args
        self.assertEqual(target, str(other))
        self.assertIn("## Code review", prompt)
        self.assertIn("Check retries", prompt)
        [event] = self.events(root)
        self.assertEqual(event["event"], "send-peer-unknown")
        self.assertEqual((event["mode"], event["focus"]), ("code-review", "Check retries"))

    def test_naming_the_pairs_own_socket_keeps_the_codex_transport(self) -> None:
        self.fake_codex("exit 0")
        for index, route in enumerate(ROUTES):
            root, _, own = self.prepare(route, f"own{index}")
            link = self.root / f"link{index}.sock"
            link.symlink_to(own)
            for target in (own, link):
                with self.subTest(command=route[0], target=target.name):
                    self.calls.unlink(missing_ok=True)
                    (root / "inbox" / f"{route[2]}.md").write_text("material\n", encoding="utf-8")
                    pty, _, error = self.send(route, f"own{index}", "--target", str(target))
                    self.assertIsNone(error)
                    pty.assert_not_called()
                    self.assertEqual(self.queued(), 1)
                    event = self.events(root)[-1]
                    self.assertEqual((event["target"], event["native_session_id"]), (str(own), THREAD))

    def test_unusable_target_stops_before_archiving(self) -> None:
        self.fake_codex("exit 0")
        plain = self.root / "plain-file"
        plain.write_text("not a socket", encoding="utf-8")
        for index, route in enumerate(ROUTES):
            root, inbox, _ = self.prepare(route, f"bad{index}")
            for target in ("", "  ", str(self.root / "missing.sock"), str(plain)):
                with self.subTest(command=route[0], target=target):
                    pty, _, error = self.send(route, f"bad{index}", "--target", target)
                    self.assertIsNotNone(error)
                    pty.assert_not_called()
                    self.assertEqual(self.queued(), 0)
                    self.assertTrue(inbox.is_file())
                    self.assertEqual(list((root / "artifacts").iterdir()), [])
                    self.assertEqual(self.events(root), [])

    def test_confirmed_submission_is_recorded_without_fallback(self) -> None:
        self.fake_codex("exit 0")
        for index, route in enumerate(ROUTES):
            with self.subTest(command=route[0]):
                root, _, own = self.prepare(route, f"ok{index}")
                pty, output, error = self.send(route, f"ok{index}")
                self.assertIsNone(error)
                pty.assert_not_called()
                self.assertEqual(self.queued(), 1)
                [event] = self.events(root)
                self.assertEqual(
                    (event["event"], event["transport"], event["status"], event["native_session_id"], event["target"]),
                    (route[0], "codex-queue", "submitted", THREAD, str(own)),
                )
                self.assertIn("does not mean read or finished", output)

    def test_code_review_reaches_bound_codex_by_reference(self) -> None:
        route = ROUTES[0]
        root, inbox, own = self.prepare(route, "review")
        inbox.write_text("Private handoff text", encoding="utf-8")
        self.fake_codex(f"printf '%s' \"$5\" > '{self.root / 'prompt'}'")
        pty, _, error = self.send(route, "review", "--code-review", "--focus", "检查重试")
        self.assertIsNone(error)
        pty.assert_not_called()
        self.assertEqual(self.queued(), 1)
        [event] = self.events(root)
        self.assertEqual((event["target"], event["native_session_id"]), (str(own), THREAD))
        self.assertEqual((event["mode"], event["focus"]), ("code-review", "检查重试"))
        prompt = (self.root / "prompt").read_text(encoding="utf-8")
        self.assertIn("## Code review", prompt)
        self.assertIn("检查重试", prompt)
        self.assertIn(event["artifact"], prompt)
        self.assertNotIn("Private handoff text", prompt)

    def test_proven_unavailable_queue_falls_back_to_the_same_runtime_once(self) -> None:
        self.fake_codex(f"cat >&2 <<'EOF'\n{USAGE_ERROR}\nEOF\nexit 2")
        for index, route in enumerate(ROUTES):
            with self.subTest(command=route[0]):
                root, _, own = self.prepare(route, f"fallback{index}")
                pty, output, error = self.send(route, f"fallback{index}")
                self.assertIsNone(error)
                pty.assert_called_once()
                self.assertEqual(pty.call_args.args[0], str(own))
                [event] = self.events(root)
                self.assertEqual((event["transport"], event["status"]), ("pty", "submitted"))
                self.assertIn("exited with 2", event["queue_error"])
                self.assertNotIn("native_session_id", event)
                self.assertIn("(pty)", output)

    def test_unconfirmed_submission_is_never_repeated_or_reported_as_sent(self) -> None:
        failures = {
            "timeout": "exec sleep 5",
            "error": "echo 'Error: connection closed' >&2; exit 1",
            "signal": "kill -9 $$",
        }
        for name, body in failures.items():
            for route in ROUTES:
                with self.subTest(command=route[0], failure=name), patch(
                    "agents_owl.cli.CODEX_QUEUE_TIMEOUT", 0.5
                ):
                    self.fake_codex(body)
                    pair = f"{name}-{route[1]}"
                    root, inbox, _ = self.prepare(route, pair)
                    pty, output, error = self.send(route, pair)
                    self.assertEqual(self.queued(), 1)
                    pty.assert_not_called()
                    self.assertIn("could not confirm", error or "")
                    self.assertIn("Check the receiving session first", error or "")
                    self.assertEqual(output, "")
                    [artifact] = (root / "artifacts").iterdir()
                    self.assertEqual(artifact.read_text(encoding="utf-8"), "material\n")
                    self.assertIn(str(artifact), error or "")
                    self.assertFalse(inbox.exists())
                    [event] = self.events(root)
                    self.assertEqual(
                        (event["event"], event["status"], event["transport"], event["artifact"]),
                        (f"{route[0]}-unknown", "unknown", "codex-queue", str(artifact)),
                    )
                    self.assertTrue(event["error"])

    def test_failed_terminal_write_is_recorded_as_unknown(self) -> None:
        other = self.listen(self.root / "other.sock")
        for index, route in enumerate(ROUTES):
            with self.subTest(command=route[0]):
                root, _, _ = self.prepare(route, f"pty{index}")
                _, output, error = self.send(
                    route, f"pty{index}", "--target", str(other), side_effect=SessionManagerError("write failed"),
                )
                self.assertIn("write failed", error or "")
                self.assertEqual(output, "")
                [event] = self.events(root)
                self.assertEqual(
                    (event["event"], event["transport"], event["target"]), (f"{route[0]}-unknown", "pty", str(other)),
                )

    def test_text_that_never_reaches_the_input_box_is_not_reported_as_sent(self) -> None:
        other = self.listen(self.root / "other.sock")
        for index, route in enumerate(ROUTES):
            with self.subTest(command=route[0]):
                root, _, _ = self.prepare(route, f"dialog{index}")
                pty, output, error = self.send(route, f"dialog{index}", "--target", str(other), return_value=False)
                pty.assert_called_once()
                self.assertIn("Enter was not pressed", error or "")
                self.assertEqual(output, "")
                [event] = self.events(root)
                self.assertEqual((event["event"], event["status"]), (f"{route[0]}-unknown", "unknown"))
                self.assertEqual(len(list((root / "artifacts").iterdir())), 1)

    def test_queue_outcomes_require_evidence(self) -> None:
        def stderr(text: str, code: int) -> str:
            return f"cat >&2 <<'EOF'\n{text}\nEOF\nexit {code}"

        for body, expected in (
            ("exit 0", "submitted"),
            (stderr(USAGE_ERROR, 2), "unavailable"),
            (stderr(NO_ROLLOUT, 1), "unavailable"),
            (stderr("error: something else", 2), "unknown"),
            (stderr(NO_ROLLOUT.replace(THREAD, "another-thread"), 1), "unknown"),
            (stderr("Error: thread/queue/add failed: connection reset", 1), "unknown"),
            ("exit 1", "unknown"),
            ("printf '\\377\\376' >&2; exit 1", "unknown"),
        ):
            with self.subTest(body=body):
                self.fake_codex(body)
                self.assertEqual(queue_codex_prompt(THREAD, "review this")[0], expected)
        (self.bin / "codex").write_text("#!/no/such/interpreter\n", encoding="utf-8")
        self.assertEqual(queue_codex_prompt(THREAD, "review this")[0], "unavailable")
        with patch("agents_owl.cli.shutil.which", return_value=None):
            self.assertEqual(queue_codex_prompt(THREAD, "review this")[0], "unavailable")

    def test_interrupting_the_queue_command_is_unknown(self) -> None:
        self.fake_codex("exec sleep 5")
        with patch("agents_owl.cli.subprocess.Popen.communicate", side_effect=KeyboardInterrupt):
            self.assertEqual(queue_codex_prompt(THREAD, "review this")[0], "unknown")

    def test_queue_command_line(self) -> None:
        self.fake_codex(f"printf '%s\\n' \"$@\" > '{self.root / 'argv'}'")
        queue_codex_prompt(THREAD, "review this handoff")
        self.assertEqual(
            (self.root / "argv").read_text(encoding="utf-8").splitlines(),
            ["queue", "--thread", THREAD, "--message", "review this handoff"],
        )


if __name__ == "__main__":
    unittest.main()
