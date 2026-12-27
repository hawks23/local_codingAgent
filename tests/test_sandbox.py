"""Check tool routing everywhere and real sandbox enforcement on Linux."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import sandbox
from tools.bash import bash
from tools.read_file import read_file
from tools.string_replace import string_replace
from tools.write_file import write_file


class SandboxTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.workspace = self.root / "workspace"
        self.enterContext(patch.object(sandbox, "WORKSPACE", self.workspace))

    def test_missing_helper_never_runs_the_tool_on_the_host(self):
        self.enterContext(patch.object(sys, "platform", "linux"))
        self.enterContext(patch.object(sandbox, "HELPER", self.root / "missing"))
        with patch("subprocess.run") as run:
            self.assertIn("Sandbox unavailable", bash("echo hello"))
            self.assertIn("Sandbox unavailable", write_file("hello.txt", "hello"))
            self.assertIn("Sandbox unavailable", read_file("hello.txt"))
            self.assertIn("Sandbox unavailable", string_replace("hello.txt", "hello", "bye"))
            run.assert_not_called()

    def test_only_workspace_is_writable(self):
        profile = sandbox.permission_profile()
        self.assertEqual(profile["network"], "restricted")
        entries = profile["file_system"]["entries"]
        writes = [rule["path"]["path"] for rule in entries if rule["access"] == "write"]
        self.assertEqual(writes, [str(self.workspace)])

    def test_command_and_environment(self):
        self.enterContext(patch.object(sys, "platform", "linux"))
        self.enterContext(patch.object(Path, "is_file", return_value=True))
        self.enterContext(patch("os.access", return_value=True))
        with patch("subprocess.run") as run:
            bash("echo hello")
        args, kwargs = run.call_args
        command = args[0]
        self.assertEqual(command[0], str(sandbox.HELPER))
        profile = json.loads(command[command.index("--permission-profile") + 1])
        self.assertEqual(profile, sandbox.permission_profile())
        self.assertEqual(command[command.index("--") + 1], "/bin/bash")
        self.assertEqual(kwargs["cwd"], self.workspace)
        self.assertEqual(kwargs["env"]["TMPDIR"], str(self.workspace / ".tmp"))
        self.assertNotIn("WSL_INTEROP", kwargs["env"])

    def test_workspace_cannot_be_a_symlink(self):
        with patch.object(Path, "is_symlink", return_value=True):
            with self.assertRaisesRegex(OSError, "symlink"):
                sandbox.prepare_workspace()
        self.assertFalse(self.workspace.exists())

    def test_worker_preserves_file_contents(self):
        # Exercise only the worker protocol using disposable files on any platform.
        def run_worker(command, input_text):
            return subprocess.run(
                [sys.executable, *command[1:]], cwd=self.root, input=input_text,
                capture_output=True, encoding="utf-8", check=True,
            )

        with patch.object(sandbox, "run_in_sandbox", run_worker):
            original = "first\r\nsecond '☃'\n"
            self.assertEqual(write_file("sample.txt", original), "Wrote sample.txt")
            self.assertEqual(read_file("sample.txt"), original)
            self.assertIn("Replaced 1 match", string_replace("sample.txt", "first", "new"))
            self.assertEqual(read_file("sample.txt"), original.replace("first", "new"))

    @unittest.skipUnless(sys.platform == "linux", "Requires the Linux sandbox")
    def test_live_workspace_and_scratch(self):
        self.assertEqual(write_file("sample.txt", "one"), "Wrote sample.txt")
        self.assertIn("Replaced 1 match", string_replace("sample.txt", "one", "two"))
        self.assertEqual(read_file("sample.txt"), "two")
        result = bash('cat sample.txt > "$TMPDIR/copy"')
        self.assertIn("Exit code: 0", result, result)
        self.assertEqual(read_file(".tmp/copy"), "two")

    @unittest.skipUnless(sys.platform == "linux", "Requires the Linux sandbox")
    def test_live_subagent_cannot_write_in_the_workspace(self):
        self.assertEqual(write_file("sample.txt", "original"), "Wrote sample.txt")
        self.assertIn("original", bash("cat sample.txt", read_only=True))
        self.assertNotIn("Exit code: 0", bash("echo changed > sample.txt", read_only=True))
        self.assertEqual(read_file("sample.txt"), "original")

    @unittest.skipUnless(sys.platform == "linux", "Requires the Linux sandbox")
    def test_live_restrictions(self):
        outside = self.root / "outside.txt"
        outside.write_text("original")
        self.workspace.mkdir()
        (self.workspace / "link").symlink_to(outside)
        self.assertEqual(read_file("../outside.txt"), "original")
        self.assertIn("Error", write_file("../outside.txt", "changed"))
        self.assertIn("Error", string_replace("link", "original", "changed"))
        self.assertNotIn("Exit code: 0", bash("echo changed > link"))
        self.assertEqual(outside.read_text(), "original")
        self.assertNotIn("Exit code: 0", bash("mktemp /tmp/agent-test.XXXXXXXX"))
        for name in (".git", ".agents", ".codex", ".aws"):
            self.assertNotIn("Exit code: 0", bash(f"mkdir -p {name} && touch {name}/probe"))
        self.assertIn("PermissionError", bash("python3 -c 'import socket; socket.socket()'"))
