"""Check working history without a live model or access to the user's files."""

import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ollama import ChatResponse

from context.history import CAP, STUB, ToolHistory, estimate
from tools import sandbox


def tool(text):
    return {"role": "tool", "tool_name": "read_file", "content": text}


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.history = ToolHistory()
        self.prefix = [{"role": "system", "content": "Rules"}, {"role": "user", "content": "Goal"}]
        # Exercise the actual file worker with a disposable workspace on any OS.
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.scratch = self.root / ".tmp"
        self.scratch.mkdir()

        def run_worker(command, input_text):
            return subprocess.run(
                [sys.executable, *command[1:]], cwd=self.root, input=input_text,
                capture_output=True, encoding="utf-8", check=True,
            )

        self.enterContext(patch.object(sandbox, "run_in_sandbox", run_worker))

    def test_only_oversized_results_are_saved_and_cleanup_is_request_local(self):
        short = "a" * CAP
        self.assertEqual(self.history.cap(short), short)
        self.assertEqual(list(self.scratch.iterdir()), [])
        text = short + "☃\r\nlast line"
        preview = self.history.cap(text)
        path, = self.scratch.iterdir()
        self.assertIn(f".tmp/{path.name}", preview)
        self.assertEqual(path.read_bytes(), text.encode())
        other = ToolHistory()
        other.cap(text)
        self.history.sweep()
        self.assertFalse(path.exists())
        self.assertEqual(len(list(self.scratch.iterdir())), 1)
        other.sweep()

    def test_unavailable_scratch_still_returns_preview(self):
        with patch("context.history.run_file_tool", return_value="Error running save_output"):
            result = self.history.cap("x" * (CAP + 1))
        self.assertTrue(result.startswith("x" * CAP))
        self.assertIn("could not be saved", result)

    def test_strip_leaves_protected_and_live_results_unchanged(self):
        text = "a" * 800
        messages = self.prefix + [tool(text), tool(text), tool(text)]
        self.history.locked = 3
        self.assertEqual(self.history.strip(messages, end=4), 1)
        self.assertEqual(messages[2]["content"], text)
        self.assertEqual(messages[3]["content"].splitlines()[0], text[:STUB])
        self.assertEqual(messages[4]["content"], text)
        self.assertEqual(self.history.strip(messages, end=4), 0)

    def test_fit_drops_oldest_result_first_and_preserves_call_structure(self):
        call = {"role": "assistant", "tool_calls": [{"function": {}}, {"function": {}}]}
        messages = self.prefix + [call, tool("old" * 500), tool("new" * 500)]
        budget = estimate(messages) - 200
        self.assertEqual(self.history.fit(messages, budget, live_start=5), 1)
        self.assertLessEqual(estimate(messages), budget)
        self.assertEqual(messages[:3], self.prefix + [call])
        self.assertIn("dropped", messages[3]["content"])
        self.assertEqual(messages[4], tool("new" * 500))

    def test_saved_path_survives_stripping_and_emergency_fitting(self):
        preview = self.history.cap("a" * (CAP + 1))
        path, = self.scratch.iterdir()
        messages = self.prefix + [tool(preview)]
        self.history.strip(messages, end=3)
        self.assertIn(path.name, messages[2]["content"])
        self.history.fit(messages, budget=100, live_start=3)
        self.assertIn(path.name, messages[2]["content"])
        self.assertLess(len(messages[2]["content"]), STUB)

    def test_unseen_result_remains_accessible_if_it_cannot_fit(self):
        text = "abc" * 2000
        messages = self.prefix + [tool(text)]
        self.history.fit(messages, budget=100, live_start=2)
        path, = self.scratch.iterdir()
        self.assertIn(path.name, messages[2]["content"])
        self.assertEqual(path.read_text(), text)

    def test_interrupted_request_removes_only_its_saved_results(self):
        with patch.dict(os.environ, OLLAMA_MODEL="local", OLLAMA_HOST="http://localhost:11434"):
            import agent

        user_file = self.scratch / "notes.txt"
        user_file.write_text("keep")

        def interrupt(prompt, history, on_event):
            history.cap("a" * (CAP + 1))
            self.assertEqual(len(list(self.scratch.iterdir())), 2)
            raise KeyboardInterrupt

        with patch.object(agent, "run_agent", interrupt), self.assertRaises(KeyboardInterrupt):
            agent.generate("Read a long file")
        self.assertEqual(list(self.scratch.iterdir()), [user_file])

    def test_agent_can_skip_summary_after_trimming_and_keeps_full_trace(self):
        with patch.dict(os.environ, OLLAMA_MODEL="local", OLLAMA_HOST="http://localhost:11434"):
            import agent

        def read(path, tokens):
            call = {"function": {"name": "read_file", "arguments": {"path": path}}}
            return ChatResponse(done=True, prompt_eval_count=tokens, message={"role": "assistant", "tool_calls": [call]})

        replies = [
            [read("big.py", 100)], [read("small.py", 6950)],
            [ChatResponse(done=True, message={"role": "assistant", "content": "Done"})],
        ]
        events = []
        text = "source code" * 1200
        with (
            patch.object(agent, "CONTEXT_WINDOW", 8192),
            patch.object(agent.client, "chat", side_effect=replies) as chat,
            patch.object(agent, "read_file", side_effect=[text, "small result"]),
            patch("context.reminder.git_branch", return_value="test"),
        ):
            agent.generate("Review files", on_event=lambda kind, data: events.append((kind, data)))

        self.assertEqual(chat.call_count, 3)
        self.assertIn(("tool_result", text), events)
        second, third = [call.kwargs["messages"] for call in chat.call_args_list[1:]]
        self.assertTrue(second[3]["content"].startswith(text[:CAP]))
        self.assertTrue(third[3]["content"].startswith(text[:STUB]))
        self.assertIn(".tmp/output-", third[3]["content"])
        self.assertLess(len(third[3]["content"]), 500)
        self.assertEqual(third[-2]["content"], "small result")
        self.assertEqual(list(self.scratch.iterdir()), [])
