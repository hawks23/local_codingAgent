"""Exercise compaction without running a model or executing shell commands."""

import os
import unittest
from unittest.mock import Mock, patch

from ollama import ChatResponse, ResponseError

from context.budget import PromptContext
from context.compact import compact, render, tail_start
from context.history import ToolHistory, estimate


def reply(content="", calls=(), tokens=100):
    return ChatResponse(
        done=True, prompt_eval_count=tokens,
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
        messages = [
            {"role": "system", "content": "Rules"},
            {"role": "user", "content": "Goal"},
            {"role": "assistant", "content": "x" * 8000},
        ]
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
            {"role": "user", "content": "Original goal"},
            {"role": "user", "content": "<summary>Earlier work</summary>"},
            {"role": "assistant", "content": "New findings " * 800},
        ]
        client = Mock()
        client.chat.return_value = reply("Earlier work and new findings")
        updated = compact(messages, client, "local", 4096)
        transcript = client.chat.call_args.kwargs["messages"][1]["content"]
        self.assertIn("Earlier work", transcript)
        self.assertIn("New findings", transcript)
        self.assertEqual(updated[:2], messages[:2])
        self.assertEqual(len(updated), 3)
        self.assertIn("Earlier work and new findings", updated[2]["content"])

    def test_repeated_small_rounds_leave_headroom_for_the_next_call(self):
        manager = Mock(window=8192, model="local")
        manager.client.chat.return_value = reply("Checked the directory. Fix the output path next.")
        goal = [{"role": "system", "content": "Rules " * 700}, {"role": "user", "content": "Goal"}]
        messages = goal.copy()
        for index in range(45):
            function = {"name": "bash", "arguments": {"command": f"ls project{index}"}}
            messages.extend([
                {"role": "assistant", "tool_calls": [{"function": function}]},
                {"role": "tool", "tool_name": "bash", "content": "output " * 30},
            ])
        context = PromptContext(messages, ToolHistory(), manager)
        latest = [{"role": "user", "content": "New report"}]
        messages.extend(latest)
        tools = [{"description": "tool description " * 150}]
        reminder = [{"role": "user", "content": "current state " * 100}]
        before = estimate(messages + reminder) + estimate(tools)
        request = context.prepare(reminder, tools, continuing=False)
        after = estimate(request["messages"]) + estimate(tools)

        self.assertGreater(before, 8192 * 0.75)
        self.assertLessEqual(after, 8192 * 0.55)
        self.assertEqual(context.messages[:2], goal)
        self.assertEqual(context.messages[-1], latest[0])
        self.assertIn("<summary>", context.messages[2]["content"])
        self.assertEqual(context.messages[3]["role"], "assistant")
        self.assertEqual(request["options"]["num_predict"], 8192 - after - 512)
        manager.client.chat.assert_called_once()

    def test_large_successful_edit_is_small_in_history_and_intact_in_trace(self):
        manager = Mock(window=8192, model="local")
        context = PromptContext([{"role": "system", "content": "Rules"},
                                 {"role": "user", "content": "Goal"}], ToolHistory(), manager)
        body = "source" * 4500
        call = reply(calls=[("write_file", {"path": "app.py", "content": body})])
        original = call.message.model_dump()
        context.messages.extend([
            original, {"role": "tool", "tool_name": "write_file", "content": "Wrote app.py"},
        ])
        request = context.prepare([], [], continuing=False)
        self.assertIn(body, str(original))
        self.assertNotIn(body, str(request))
        self.assertIn("Wrote app.py", str(request))
        manager.client.chat.assert_not_called()

    def test_running_task_continues_with_summary_recent_calls_and_todos(self):
        with patch.dict(os.environ, OLLAMA_MODEL="local", OLLAMA_HOST="http://localhost:11434"):
            import agent

        steps = [{"content": "Run tests", "status": "in_progress"}]
        replies = [
            # Earlier assistant text remains large even after tool previews shrink.
            [reply("Code review notes. " * 800, calls=[("read_file", {"path": "app.py"})])],
            [reply(calls=[("write_todos", {"todos": steps}), ("bash", {"command": "pwd"})], tokens=6870)],
            reply("## Goal\nTest app.py\n## State\nRead app.py"),
            [reply("Finished")],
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
        self.assertEqual(messages[1]["content"], "Test app.py")
        self.assertIn("<summary>", messages[2]["content"])
        self.assertEqual([m["role"] for m in messages[3:-1]], ["assistant", "tool", "tool"])
        self.assertIn("[in_progress] Run tests", messages[-1]["content"])
        self.assertLess(estimate(messages), estimate(second["messages"]))
