"""Verify that real tool outcomes outlive lossy summaries."""

import os
import unittest
from unittest.mock import patch

from context.progress import TaskProgress
from tests.test_generation import chunk

SUCCESS = "Exit code: 0\nstdout:\nOK\nstderr:\n"
FAILURE = "Exit code: 1\nstdout:\n\nstderr:\nTraceback\nFileNotFoundError: missing events/"


class ProgressTests(unittest.TestCase):
    def test_only_a_matching_success_retires_a_failure(self):
        progress = TaskProgress()
        progress.record("bash", {"command": "python generate.py"}, FAILURE)
        progress.record("bash", {"command": "ls"}, SUCCESS)
        self.assertIn("FileNotFoundError", progress.prompt())
        progress.record("bash", {"command": "python generate.py"}, SUCCESS)
        self.assertNotIn("FileNotFoundError", progress.prompt())
        self.assertIn("python generate.py", progress.prompt())

    def test_failed_write_is_not_reported_as_an_edit(self):
        progress = TaskProgress()
        args = {"path": "app.py", "content": "private file body"}
        progress.record("write_file", args, "Error writing app.py: access denied")
        self.assertNotIn("Files written", progress.prompt())
        self.assertIn("access denied", progress.prompt())
        progress.record("write_file", args, "Wrote app.py")
        progress.record("string_replace", {"path": "app.py"}, "Replaced 1 match in app.py")
        self.assertEqual(progress.prompt(), "Files written or edited: app.py")
        self.assertEqual(TaskProgress().prompt(), "")

    def test_large_or_repeated_observations_stay_small(self):
        progress = TaskProgress()
        for index in range(100):
            progress.record("read_file", {"path": "notes.txt"}, "private text")
            progress.record("bash", {"command": f"run {index}"}, FAILURE + "x" * 10000)
        state = progress.prompt()
        self.assertEqual(state.count("notes.txt"), 1)
        self.assertNotIn("private text", state)
        self.assertIn("run 99", state)
        self.assertNotIn("run 10", state)
        self.assertLess(len(state), 1000)

    def test_observatory_error_plan_and_delivery_survive_compaction(self):
        with patch.dict(os.environ, OLLAMA_MODEL="local", OLLAMA_HOST="http://localhost:11434"):
            import agent

        path = "agent_observatory/scripts/generate_events.py"
        goal = "Build Agent Observatory"
        steps = [
            {"status": "done", "content": "Research"},
            {"status": "in_progress", "content": "Generate events"},
            {"status": "pending", "content": "Test dashboard"},
        ]
        first = [
            ("write_todos", {"todos": steps}),
            ("task", {"description": "Review schema"}),
            ("wait_for_agent", {"task_id": "all"}),
            ("write_file", {"path": path, "content": "# generated"}),
            ("bash", {"command": "python scripts/generate_events.py"}),
        ]
        replies = [
            [chunk("Exploration notes. " * 150, calls=first, reason="stop")],
            [chunk(calls=[("bash", {"command": "ls"})], reason="stop", tokens=6600)],
            chunk("Earlier work happened.", reason="stop"),
            [chunk("Investigating the path.", reason="stop")],
        ]
        # The useful exception comes after a long traceback. The handoff omits it.
        error = FAILURE.replace("Traceback", "Traceback" + "\nframe" * 1000)
        with (
            patch.object(agent, "CONTEXT_WINDOW", 8192),
            patch.object(agent.client, "chat", side_effect=replies) as chat,
            patch.object(agent, "write_file", return_value=f"Wrote {path}") as write,
            patch.object(agent, "bash", side_effect=[error, SUCCESS]),
            patch("subagents.explorer.task", return_value="Schema reviewed"),
            patch("context.reminder.git_branch", return_value="test"),
        ):
            agent.generate(goal)

        write.assert_called_once()
        last = chat.call_args.kwargs["messages"]
        self.assertEqual(last[1]["content"], goal)
        self.assertIn("<summary>", last[2]["content"])
        self.assertNotIn("FileNotFoundError", str(last[:-1]))
        self.assertEqual(last[-2]["content"], SUCCESS)
        reminder = last[-1]["content"]
        self.assertIn("<task_state>", reminder)
        self.assertIn(path, reminder)
        self.assertIn("FileNotFoundError: missing events/", reminder)
        self.assertIn("Subagent reports delivered: 1/1", reminder)
        self.assertIn("[done] Research", reminder)
        self.assertIn("[in_progress] Generate events", reminder)
        self.assertIn("[pending] Test dashboard", reminder)
        self.assertNotIn("Schema reviewed", reminder)
