"""Verify delegation with scripted Ollama replies and no external tool execution."""

import os
import unittest
from threading import Barrier, Event
from unittest.mock import Mock, patch

from ollama import ChatResponse, ResponseError

from subagents import explorer
from subagents.manager import MAX_WORKERS, SubagentManager
from tools import sandbox


def reply(content="", calls=()):
    return ChatResponse(done=True, message={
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

    def test_parent_works_while_both_children_run_and_uses_fast_report_first(self):
        started = Barrier(3, timeout=5)
        finish_slow = Event()
        parent_calls = []
        events = []

        def emit(kind, data):
            events.append((kind, data))
            if kind == "waiting":
                finish_slow.set()

        manager = SubagentManager(self.agent.client, "local", 8192, emit)

        def chat(messages, tools, stream, **kwargs):
            result = respond(messages, tools)
            return [result] if stream else result

        def respond(messages, tools):
            names = {tool["function"]["name"] for tool in tools}
            if "task" in names:
                parent_calls.append(messages)
                self.assertIn("wait_for_agent", names)
                if len(parent_calls) == 1:
                    return reply(calls=[
                        ("task", {"description": "First question"}),
                        ("task", {"description": "Second question"}),
                    ])
                if len(parent_calls) == 2:
                    self.assertIn("<subagents>", messages[-1]["content"])
                    started.wait()
                    return reply(calls=[("bash", {"command": "independent work"})])
                if len(parent_calls) == 3:
                    self.assertIn("Report for Second question", str(messages))
                    self.assertNotIn("Report for First question", str(messages))
                    self.assertIn("agent_01", messages[-1]["content"])
                    self.assertNotIn("agent_02", messages[-1]["content"])
                    return reply("Premature answer")
                return reply("Combined findings")

            self.assertEqual(names, {"bash", "read_file", "read_skill"})
            self.assertNotIn("Parent only", str(messages))
            question = messages[1]["content"]
            if len(messages) == 2:
                started.wait()
                return reply(calls=[("read_file", {"path": question})])
            self.assertEqual(messages[-1]["content"], "raw " + question)
            if question == "First question":
                self.assertTrue(finish_slow.wait(timeout=5))
            return reply("Report for " + question)

        def independent_work(command):
            self.assertEqual(command, "independent work")
            self.assertFalse(finish_slow.is_set())
            manager.tasks["agent_02"].future.result(timeout=5)
            return "Prepared files"

        with (
            patch.object(self.agent, "SubagentManager", return_value=manager),
            patch.object(self.agent.client, "chat", side_effect=chat),
            patch.object(self.agent, "bash", side_effect=independent_work),
            patch.object(explorer, "read_file", side_effect=lambda path: "raw " + path),
        ):
            result = self.agent.generate("Parent only", on_event=emit)

        self.assertEqual(result.message.content, "Combined findings")
        final = str(parent_calls[-1][1:])  # The system prompt explains the <subagents> tag.
        self.assertEqual(final.count("Report for First question"), 1)
        self.assertEqual(final.count("Report for Second question"), 1)
        self.assertNotIn("<subagents>", final)
        self.assertIn("Subagent reports delivered: 2/2 (0 failed)", final)
        self.assertNotIn("Premature answer", final)
        self.assertNotIn(("preview", "Premature answer"), events)
        self.assertNotIn("raw ", final)
        ids = {data["id"] for kind, data in events if kind == "subagent"}
        self.assertEqual(ids, {"agent_01", "agent_02"})
        self.assertEqual(sum(kind == "waiting" for kind, data in events), 1)

    def test_invented_nested_tasks_and_mutations_are_blocked(self):
        client = Mock()
        client.chat.side_effect = [
            reply(calls=[
                ("task", {"description": "Try to delegate"}),
                ("wait_for_agent", {"task_id": "all"}),
                ("write_todos", {"todos": []}),
                ("write_file", {"path": "no", "content": "no"}),
                ("string_replace", {}),
            ]),
            reply("No changes"),
        ]
        result = explorer.task("Inspect code", client, "local", 8192, Mock())
        self.assertEqual(result, "No changes")
        self.assertEqual(client.chat.call_count, 2)
        messages = client.chat.call_args.kwargs["messages"]
        self.assertTrue(all(m["content"].startswith("Blocked:") for m in messages[3:]))
        self.assertEqual(len(messages[3:]), 5)

    def test_shell_permissions_cannot_be_overridden_by_model_arguments(self):
        call = reply(calls=[("bash", {"command": "pwd", "read_only": False})]).message.tool_calls[0]
        with patch("tools.bash.run_in_sandbox") as run:
            explorer.execute(call.function, Mock())
        self.assertTrue(run.call_args.kwargs["read_only"])
        profile = sandbox.permission_profile(read_only=True)
        self.assertEqual(profile["network"], "restricted")
        self.assertEqual([rule["access"] for rule in profile["file_system"]["entries"]], ["read"])

    def test_truncated_exploration_never_runs_its_shell_command(self):
        client = Mock()
        response = reply(calls=[("bash", {"command": "ls"})])
        response.done_reason = "length"
        client.chat.return_value = response
        with patch.object(explorer, "bash") as run:
            report = explorer.task("Read the tree", client, "local", 8192, Mock())
        run.assert_not_called()
        self.assertIn("incomplete tool request", report)

    def test_turn_limit_returns_partial_findings(self):
        client = Mock()
        client.chat.return_value = reply("Found parser", [("read_file", {"path": "app.py"})])
        with patch.object(explorer, "read_file", return_value="code"):
            result = explorer.task("Find parser", client, "local", 8192, Mock())
        self.assertEqual(client.chat.call_count, 12)
        self.assertIn("Partial findings: Found parser", result)

    def test_wait_one_then_all_delivers_each_report_once_including_failures(self):
        manager = SubagentManager(Mock(), "local", 8192)
        self.addCleanup(manager.close)

        def explore(description, *args, **kwargs):
            if description == "broken":
                raise ResponseError("unavailable")
            return "OK"

        with patch.object(explorer, "task", side_effect=explore):
            self.assertIn("agent_01", manager.spawn("broken"))
            self.assertIn("agent_02", manager.spawn("working"))
            self.assertIn("Unknown", manager.wait_for_agent("agent_99"))
            self.assertIn("OK", manager.wait_for_agent("agent_02"))
            self.assertIn("already delivered", manager.wait_for_agent("agent_02"))
            failed = manager.wait_for_agent("all")
            self.assertIn('status="failed"', failed)
            self.assertIn("unavailable", failed)
            self.assertNotIn("OK", failed)
            self.assertEqual(manager.collect_results(), [])
            self.assertIn("2/2 (1 failed)", manager.delivery_summary())
            self.assertFalse(manager.outstanding())

    def test_wait_tool_returns_report_without_a_second_automatic_message(self):
        calls = [
            ("task", {"description": "Read the parser"}),
            ("wait_for_agent", {"task_id": "agent_01"}),
        ]
        with (
            patch.object(explorer, "task", return_value="Parser details"),
            patch.object(self.agent.client, "chat", side_effect=[[reply(calls=calls)], [reply("Done")]]) as chat,
        ):
            self.agent.generate("Investigate")
        messages = chat.call_args.kwargs["messages"]
        self.assertEqual(str(messages).count("Parser details"), 1)
        self.assertEqual(messages[-2]["tool_name"], "wait_for_agent")
        self.assertIn("Parser details", messages[-2]["content"])

    def test_shutdown_cancels_queued_work_and_signals_active_workers(self):
        started = Barrier(MAX_WORKERS + 1, timeout=5)

        def explore(*args, stop):
            started.wait()
            return "Stopped" if stop.wait(timeout=5) else "Timeout"

        manager = SubagentManager(Mock(), "local", 8192)
        with patch.object(explorer, "task", side_effect=explore):
            for index in range(MAX_WORKERS + 1):
                manager.spawn(f"question {index}")
            queued = f"agent_{MAX_WORKERS + 1:02d}"
            started.wait()
            self.assertIn(f"[queued] {queued}", manager.prompt())
            manager.close()
            self.assertTrue(manager.tasks[queued].future.cancelled())
            self.assertEqual(manager.tasks["agent_01"].future.result(timeout=5)[1], "Stopped")
