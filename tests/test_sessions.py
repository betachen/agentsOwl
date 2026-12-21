from __future__ import annotations

import contextlib
import io
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from agents_owl.cli import build_parser, main, pair_runtime_socket
from agents_owl.session_manager import (
    attach_runtime, inject_runtime, launch_runtime, make_runtime_socket, runtime_state,
)


class RuntimeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()

    def test_runtime_socket_is_stable_and_name_sensitive(self) -> None:
        state = self.root / "state"
        first = make_runtime_socket(state, self.repo, "中文主题", "worker", "fixed")
        self.assertEqual(first, make_runtime_socket(state, self.repo, "中文主题", "worker", "fixed"))
        self.assertNotEqual(first, make_runtime_socket(state, self.repo, "另一主题", "worker", "fixed"))
        self.assertEqual(first.parent, state / "runtimes")
        self.assertRegex(first.name, r"^[a-f0-9]{20}\.sock$")

    def test_pair_socket_path_never_changes_between_versions(self) -> None:
        # Sessions already running under an earlier version are found by this path.
        self.assertEqual(
            pair_runtime_socket(Path("/state"), Path("/repo"), "demo", "worker"),
            Path("/state/runtimes/1941c43b66a070efd645.sock"),
        )

    def test_runtime_state_distinguishes_running_exited_and_orphaned(self) -> None:
        path = self.root / "probe.sock"
        self.assertEqual(runtime_state(str(path)), "exited")
        path.write_text("not a socket", encoding="utf-8")
        self.assertEqual(runtime_state(str(path)), "orphaned")
        path.unlink()
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(server.close)
        server.bind(str(path))
        server.listen()
        self.assertEqual(runtime_state(str(path)), "running")

    def test_commands_map_to_pair_roles(self) -> None:
        parser = build_parser()
        self.assertEqual(parser.parse_args(["i"]).role, "worker")
        self.assertEqual(parser.parse_args(["r"]).role, "peer")
        session = parser.parse_args(["session", "alchemist", "worker"])
        self.assertEqual((session.pair, session.role), ("alchemist", "worker"))
        with patch("agents_owl.cli.command_sessions") as sessions:
            main([])
        sessions.assert_called_once()

    def test_removed_commands_and_aliases_are_rejected(self) -> None:
        for argv in (
            ["impl", "topic"], ["review", "topic"], ["session", "new", "--topic", "x"], ["hook", "claude"],
            ["send-review", "demo"], ["archive-implementer", "demo"], ["archive-review", "demo"],
            ["session", "demo", "impl"], ["session", "demo", "reviewer"], ["pair-session", "demo", "worker"],
        ):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                build_parser().parse_args(argv)
            self.assertEqual(error.exception.code, 2)

    def test_attach_forces_full_screen_redraw(self) -> None:
        with patch("agents_owl.session_manager.runtime_state", return_value="running"), patch(
            "agents_owl.session_manager.require_dtach", return_value=["dtach"]
        ), patch("agents_owl.session_manager.os.isatty", return_value=True), patch(
            "agents_owl.session_manager.attach_with_redraw"
        ) as execute:
            attach_runtime("/tmp/agent.sock")
        execute.assert_called_once_with(
            ["dtach", "-a", "/tmp/agent.sock", "-z", "-r", "ctrl_l"],
            "/tmp/agent.sock",
        )

    def inject(self, prompt: str, screen: str) -> tuple[bool, list[str]]:
        """Inject into a stand-in dtach server whose terminal then draws screen."""

        path = self.root / "inject.sock"
        path.unlink(missing_ok=True)
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(server.close)
        server.bind(str(path))
        server.listen()
        pasted, pushed = threading.Event(), []

        def serve() -> None:
            server.accept()[0].close()  # runtime_state probe
            viewer, _ = server.accept()
            with viewer:
                if viewer.recv(10) == bytes((1, 0)) + bytes(8) and pasted.wait(5):
                    viewer.sendall(screen.encode())
                    viewer.recv(1)  # until the client leaves

        def push(_: list[str], target: str, text: str) -> None:
            self.assertEqual(target, str(path))
            pushed.append(text)
            pasted.set()

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        with patch("agents_owl.session_manager.require_dtach", return_value=["dtach"]), patch(
            "agents_owl.session_manager._push_input", side_effect=push
        ), patch("agents_owl.session_manager.PASTE_ECHO_TIMEOUT", 0.4):
            result = inject_runtime(str(path), prompt)
        thread.join(5)
        return result, pushed

    def test_prompt_is_submitted_once_its_text_is_visible(self) -> None:
        prompt = "请复核 this handoff\n\n1. first\nWrite to /state/inbox/peer-response.md"
        for screen in (
            "\x1b[2K\x1b[1;32mWrite to\x1b[0m /state/inbox/\r\n\x1b[3Cpeer-response.md\x1b[?25h",
            "\x1b[7m[Pasted text #4 +3 lines]\x1b[0m",
            f"[Pasted Content {len(prompt)} chars]",
        ):
            with self.subTest(screen=screen):
                self.assertEqual(
                    self.inject(prompt, screen), (True, [f"\x1b[200~{prompt}\x1b[201~", "\r"]),
                )

    def test_enter_is_not_pressed_when_the_text_does_not_appear(self) -> None:
        for screen in ("Would you like to run this command? 1. Yes 2. No", "[Pasted text #1 +99 lines]", ""):
            with self.subTest(screen=screen):
                result, pushed = self.inject("line one\nline two of the request", screen)
                self.assertFalse(result)
                self.assertNotIn("\r", pushed)

    def test_prompt_cannot_leave_bracketed_paste(self) -> None:
        _, pushed = self.inject("before\x1b[201~\ryes", "")
        self.assertEqual(pushed, ["\x1b[200~before[201~\ryes\x1b[201~"])

    def test_launch_uses_default_dtach_detach_character(self) -> None:
        socket_path = self.root / "launch.sock"
        with patch("agents_owl.session_manager.require_dtach", return_value=["dtach"]), patch(
            "agents_owl.session_manager.os.chdir"
        ) as change_dir, patch("agents_owl.session_manager.os.execvpe") as execute:
            launch_runtime(socket_path, self.repo, ["agent", "--flag"], {"EXAMPLE": "value"})

        change_dir.assert_called_once_with(self.repo)
        argv, environment = execute.call_args.args[1:]
        self.assertEqual(
            argv,
            ["dtach", "-c", str(socket_path), "-z", "-r", "winch", "agent", "--flag"],
        )
        self.assertEqual(environment["EXAMPLE"], "value")


if __name__ == "__main__":
    unittest.main()
