"""Verify delegation with scripted Ollama replies and no external tool execution."""

import os
import unittest
from threading import Barrier, Event
from unittest.mock import Mock, patch

from ollama import ChatResponse, ResponseError

from subagents import explorer as subagent
from tools import sandbox


def reply(content="", calls=()):
    return ChatResponse(message={
        "role": "assistant",
        "content": content,
        "tool_calls": [{"function": {"name": name, "arguments": args}} for name, args in calls],
    })


class SubagentTests(unittest.TestCase):
    def setUp(self):
        with patch.dict(os.environ, OLLAMA_MODEL="local", OLLAMA_HOST="http://localhost:11434"):
            import agent
        self.agent = agent
        self.enterContext(patch("context.reminder.git_branch", return_value="test"))

    def test_independent_tasks_overlap_but_reports_stay_in_order(self):
        # Both workers must reach the barrier before either can finish.
        started = Barrier(2, timeout=5)
        second_finished = Event()
        parent_calls = []
        events = []

        def chat(messages, tools, **kwargs):
            names = {tool["function"]["name"] for tool in tools}
            if "task" in names:
                parent_calls.append(messages)
                if len(parent_calls) == 1:
                    return reply(calls=[
                        ("task", {"description": "First question"}),
                        ("task", {"description": "Second question"}),
                    ])
                return reply("Combined findings")

            self.assertEqual(names, {"bash", "read_file", "read_skill"})
            self.assertNotIn("Parent only", str(messages))
            question = messages[1]["content"]
            if len(messages) == 2:
                started.wait()
                return reply(calls=[("read_file", {"path": question})])
            self.assertEqual(messages[-1]["content"], "raw " + question)
            if question == "First question":
                self.assertTrue(second_finished.wait(timeout=5))
            else:
                second_finished.set()
            return reply("Report for " + question)

        with (
            patch.object(self.agent.client, "chat", side_effect=chat),
            patch.object(subagent, "read_file", side_effect=lambda path: "raw " + path),
        ):
            result = self.agent.generate("Parent only", on_event=lambda kind, data: events.append((kind, data)))

        self.assertEqual(result.message.content, "Combined findings")
        reports = [m["content"] for m in parent_calls[1] if m["role"] == "tool"]
        self.assertEqual(reports, ["Report for First question", "Report for Second question"])
        self.assertNotIn("raw ", str(parent_calls[1]))
        indices = {data["index"] for kind, data in events if kind == "subagent"}
        self.assertEqual(indices, {1, 2})

    def test_invented_nested_tasks_and_mutations_are_blocked(self):
        client = Mock()
        client.chat.side_effect = [
            reply(calls=[
                ("task", {"description": "Try to delegate"}),
                ("write_todos", {"todos": []}),
                ("write_file", {"path": "no", "content": "no"}),
                ("string_replace", {}),
            ]),
            reply("No changes"),
        ]
        result = subagent.task("Inspect code", client, "local", 8192, Mock())
        self.assertEqual(result, "No changes")
        self.assertEqual(client.chat.call_count, 2)
        messages = client.chat.call_args.kwargs["messages"]
        self.assertTrue(all(m["content"].startswith("Blocked:") for m in messages[3:]))
        self.assertEqual(len(messages[3:]), 4)

    def test_shell_permissions_cannot_be_overridden_by_model_arguments(self):
        call = reply(calls=[("bash", {"command": "pwd", "read_only": False})]).message.tool_calls[0]
        with patch("tools.bash.run_in_sandbox") as run:
            subagent.execute(call.function, Mock())
        self.assertTrue(run.call_args.kwargs["read_only"])
        profile = sandbox.permission_profile(read_only=True)
        self.assertEqual(profile["network"], "restricted")
        self.assertEqual([rule["access"] for rule in profile["file_system"]["entries"]], ["read"])

    def test_turn_limit_returns_partial_findings(self):
        client = Mock()
        client.chat.return_value = reply("Found parser", [("read_file", {"path": "app.py"})])
        with patch.object(subagent, "read_file", return_value="code"):
            result = subagent.task("Find parser", client, "local", 8192, Mock())
        self.assertEqual(client.chat.call_count, 12)
        self.assertIn("Partial findings: Found parser", result)

    def test_failed_sibling_does_not_cancel_reports_or_reorder_other_tools(self):
        calls = reply(calls=[
            ("bash", {"command": "before"}),
            ("task", {"description": "broken"}),
            ("task", {"description": "working"}),
            ("bash", {"command": "after"}),
        ]).message.tool_calls
        order = []

        def explore(description, *args):
            order.append(description)
            if description == "broken":
                raise ResponseError("unavailable")
            return "OK"

        with patch.object(subagent, "task", side_effect=explore):
            results = list(self.agent.run_tools(calls, {"bash": lambda command: order.append(command)}, None, None))
        self.assertEqual(order[0], "before")
        self.assertEqual(order[-1], "after")
        self.assertIn("Subagent failed", results[1][1])
        self.assertEqual(results[2], ("task", "OK"))
