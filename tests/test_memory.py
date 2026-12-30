"""Exercise persistent memory in a disposable project with scripted model calls."""

import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from context import memory
from context.memory import ProjectMemory
from tests.test_generation import chunk
from tools import sandbox


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(memory, "ROOT", self.root))
        self.directory = self.root / "memory"
        self.index = self.directory / "MEMORY.md"

    def test_instructions_are_optional_and_bounded(self):
        self.assertEqual(memory.project_instructions(), "")
        (self.root / "AGENT.md").write_text("Use uv." + " " * 3000 + "End.")
        self.assertIn("Use uv.", memory.project_instructions())
        self.assertNotIn("End.", memory.project_instructions())
        self.assertFalse(self.directory.exists())

    def test_correction_updates_one_topic_and_keeps_other_notes(self):
        first = ProjectMemory("I prefer unittest. Use short examples.")
        first.remember("test-framework", "I prefer unittest.")
        first.remember("examples", "Use short examples.")
        correction = ProjectMemory("I prefer pytest.")
        correction.remember("test-framework", "I prefer pytest.")
        self.assertEqual(self.index.read_text().count("test-framework.md"), 1)
        self.assertNotIn("pytest", self.index.read_text())
        self.assertEqual(ProjectMemory("Hi").topics, ["test-framework", "examples"])
        note = self.directory / "test-framework.md"
        self.assertEqual(note.read_text(), "# test framework\n\nI prefer pytest.\n")
        self.assertIn("Use short examples.", (self.directory / "examples.md").read_text())

    def test_rejects_untrusted_paths_invented_text_and_sensitive_values(self):
        request = ProjectMemory("Use uv. My API key is example. " + "x" * 401)
        for topic, quote in [
            ("../agent", "Use uv."), ("MEMORY", "Use uv."), ("build", "Tool output"),
            ("key", "My API key is example."), ("long", "x" * 401), ("empty", ""),
        ]:
            with self.subTest(topic=topic):
                self.assertIn("Error", request.remember(topic, quote))
        self.assertFalse(self.directory.exists())

    @unittest.skipUnless(sys.platform == "linux", "Requires Linux symlinks")
    def test_symlinks_and_external_links_are_never_used_for_memory(self):
        rules = self.root / "AGENT.md"
        rules.write_text("Original")
        self.directory.mkdir()
        self.index.write_text("- [rules](../AGENT.md)\n- [edit](edit.md)\n- [gone](gone.md)\n")
        (self.directory / "edit.md").symlink_to(rules)
        request = ProjectMemory("Change")
        self.assertEqual(request.prompt(), "")
        self.assertIn("Error", request.remember("edit", "Change"))
        self.index.unlink()
        self.index.symlink_to(rules)
        self.assertIn("Error", request.remember("new", "Change"))
        self.assertEqual(rules.read_text(), "Original")

    def test_full_index_allows_corrections_without_evicting_notes(self):
        with patch.object(memory, "MAX_TOPICS", 1):
            request = ProjectMemory("Use uv. Use pip.")
            request.remember("packaging", "Use uv.")
            self.assertIn("Error", request.remember("other", "Use pip."))
            self.assertIn("Remembered", request.remember("packaging", "Use pip."))
            self.assertEqual(request.topics, ["packaging"])

    def test_unreadable_index_is_not_replaced(self):
        self.directory.mkdir()
        self.index.write_bytes(b"\xff")
        request = ProjectMemory("Use uv.")
        self.assertEqual(request.prompt(), "")
        self.assertIn("Error", request.remember("packaging", "Use uv."))
        self.assertEqual(self.index.read_bytes(), b"\xff")
        self.assertFalse((self.directory / "packaging.md").exists())

    def test_interrupted_note_write_can_be_retried(self):
        request = ProjectMemory("Use uv.")
        original_save = memory.save_text

        def fail_on_note(path, text):
            if path != self.index:
                raise OSError("disk full")
            original_save(path, text)

        with patch.object(memory, "save_text", side_effect=fail_on_note):
            self.assertIn("disk full", request.remember("packaging", "Use uv."))
        self.assertEqual(ProjectMemory("Hi").topics, [])
        self.assertIn("Remembered", request.remember("packaging", "Use uv."))
        self.assertEqual(ProjectMemory("Hi").topics, ["packaging"])

    def test_index_survives_compaction_without_entering_the_summary(self):
        with patch.dict(os.environ, OLLAMA_MODEL="local", OLLAMA_HOST="http://localhost:11434"):
            import agent

        ProjectMemory("Use uv.").remember("packaging", "Use uv.")
        replies = [
            [chunk(calls=[("bash", {"command": "ls"})], reason="stop")],
            [chunk("Found ", reason="length")],
            chunk("Listed files.", reason="stop"),
            [chunk("the files.", reason="stop")],
        ]
        with (
            patch.object(agent, "CONTEXT_WINDOW", 8192),
            patch.object(agent.client, "chat", side_effect=replies) as chat,
            patch.object(agent, "bash", return_value="file.txt"),
            patch("context.reminder.git_branch", return_value="test"),
        ):
            agent.generate("List the files.")

        first, second, summary, resumed = [call.kwargs["messages"] for call in chat.call_args_list]
        self.assertNotIn("packaging.md", str(summary))
        self.assertIn("<summary>", resumed[2]["content"])
        for messages in (first, second, resumed):
            self.assertEqual(str(messages).count("../memory/packaging.md"), 1)

    @unittest.skipUnless(sys.platform == "linux", "Requires the Linux sandbox")
    def test_fresh_request_sees_index_and_reads_one_note_in_the_sandbox(self):
        with patch.dict(os.environ, OLLAMA_MODEL="local", OLLAMA_HOST="http://localhost:11434"):
            import agent

        (self.root / "AGENT.md").write_text("Always verify examples.")
        fact = "I prefer small functions."
        save = ("remember", {"topic": "coding-style", "quote": fact})
        read = ("read_file", {"path": "../memory/coding-style.md"})
        replies = [
            [chunk(calls=[save], reason="stop")], [chunk("Saved.", reason="stop")],
            [chunk(calls=[read], reason="stop")], [chunk("Small functions.", reason="stop")],
        ]
        with (
            patch.object(sandbox, "WORKSPACE", self.root / "workspace"),
            patch.object(agent, "CONTEXT_WINDOW", 8192),
            patch.object(agent.client, "chat", side_effect=replies) as chat,
            patch("context.reminder.git_branch", return_value="test"),
        ):
            agent.generate("Remember this. " + fact)
            agent.generate("How should I structure my code?")

        first, saved, fresh, recalled = [call.kwargs["messages"] for call in chat.call_args_list]
        self.assertNotIn("<memory_index>", first[-1]["content"])
        self.assertIn("Remembered coding-style", saved[-2]["content"])
        self.assertIn("Always verify examples.", fresh[0]["content"])
        self.assertIn("../memory/coding-style.md", fresh[-1]["content"])
        self.assertNotIn(fact, str(fresh))
        self.assertIn(fact, recalled[-2]["content"])
