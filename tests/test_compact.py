"""Exercise compaction without running a model or executing shell commands."""

import os
import unittest
from unittest.mock import Mock, patch

from ollama import ChatResponse, ResponseError

from context.compact import compact, estimate, render, tail_start


def reply(content="", calls=(), tokens=100):
    return ChatResponse(
        prompt_eval_count=tokens,
        message={
            "role": "assistant",
            "content": content,
            "tool_calls": [
                {"function": {"name": name, "arguments": args}} for name, args in calls
            ],
        },
    )


class CompactionTests(unittest.TestCase):
    def test_short_request_skips_compaction(self):
        messages = [{"role": "system", "content": "Rules"}, {"role": "user", "content": "Hi"}]
        client = Mock()
        self.assertIs(compact(messages, client, "local", 8192), messages)
        client.chat.assert_not_called()

    def test_multiple_tool_results_stay_with_their_call(self):
        messages = [
            {"role": "system", "content": "Rules"},
            {"role": "user", "content": "Goal"},
            {"role": "assistant", "tool_calls": [{"function": {}}, {"function": {}}]},
            {"role": "tool", "content": "A"},
            {"role": "tool", "content": "B"},
        ]
        budget = estimate(messages[2:])
        self.assertEqual(tail_start(messages, budget), 2)
        self.assertEqual(tail_start(messages, budget - 1), len(messages))

    def test_failed_or_incomplete_summary_keeps_history(self):
        messages = [{"role": "system", "content": "Rules"}, {"role": "user", "content": "x" * 8000}]
        client = Mock()
        partial = reply("unfinished")
        partial.done_reason = "length"
        client.chat.side_effect = [ResponseError("offline"), reply(""), partial, reply("x" * 9000)]
        for _ in range(4):
            self.assertIs(compact(messages, client, "local", 4096), messages)

    def test_oversized_output_keeps_both_ends(self):
        result = {"role": "tool", "tool_name": "bash", "content": "start" + "x" * 50000 + "end"}
        transcript = render([result], 4096)
        self.assertIn("start", transcript)
        self.assertIn("end", transcript)
        self.assertLess(len(transcript), 4096 * 4)

    def test_next_compaction_includes_the_previous_summary(self):
        messages = [
            {"role": "system", "content": "Rules"},
            {"role": "user", "content": "<summary>Earlier work</summary>"},
            {"role": "assistant", "content": "New findings " * 800},
        ]
        client = Mock()
        client.chat.return_value = reply("Earlier work and new findings")
        updated = compact(messages, client, "local", 4096)
        transcript = client.chat.call_args.kwargs["messages"][1]["content"]
        self.assertIn("Earlier work", transcript)
        self.assertIn("New findings", transcript)
        self.assertEqual(len(updated), 2)
        self.assertIn("Earlier work and new findings", updated[1]["content"])

    def test_running_task_continues_with_summary_recent_calls_and_todos(self):
        with patch.dict(os.environ, OLLAMA_MODEL="local", OLLAMA_HOST="http://localhost:11434"):
            import agent

        steps = [{"content": "Run tests", "status": "in_progress"}]
        replies = [
            # Earlier assistant text remains large even after tool previews shrink.
            reply("Code review notes. " * 800, calls=[("read_file", {"path": "app.py"})]),
            reply(calls=[("write_todos", {"todos": steps}), ("bash", {"command": "pwd"})], tokens=6870),
            reply("## Goal\nTest app.py\n## State\nRead app.py"),
            reply("Finished"),
        ]
        events = []
        with (
            patch.object(agent, "CONTEXT_WINDOW", 8192),
            patch.object(agent.client, "chat", side_effect=replies) as chat,
            patch.object(agent, "read_file", return_value="source code"),
            patch.object(agent, "bash", return_value="/workspace"),
            patch("context.reminder.git_branch", return_value="test"),
        ):
            result = agent.generate("Test app.py", on_event=lambda kind, data: events.append(kind))

        first, second, summary, resumed = [call.kwargs for call in chat.call_args_list]
        self.assertEqual(result.message.content, "Finished")
        self.assertEqual(events.count("response"), 3)
        self.assertIn("compaction", events)
        self.assertNotIn("tools", summary)
        self.assertEqual(summary["model"], first["model"])
        transcript = summary["messages"][1]["content"]
        self.assertIn("Test app.py", transcript)
        self.assertIn("read_file", transcript)
        self.assertIn("source code", transcript)
        self.assertNotIn("<env>", transcript)
        messages = resumed["messages"]
        self.assertEqual(messages[0], first["messages"][0])
        self.assertIn("<summary>", messages[1]["content"])
        self.assertEqual([m["role"] for m in messages[2:-1]], ["assistant", "tool", "tool"])
        self.assertIn("[in_progress] Run tests", messages[-1]["content"])
        self.assertLess(estimate(messages), estimate(second["messages"]))
