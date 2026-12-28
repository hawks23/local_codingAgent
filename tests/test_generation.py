"""Exercise the main loop with scripted streams and no running model."""

import os
import unittest
from unittest.mock import patch

from ollama import ChatResponse, ResponseError

from context.history import estimate
from generation.answer import MAX_CONTINUATIONS, TAIL_CHARS


def chunk(text="", *, reason=None, calls=(), thinking=None, tokens=None):
    return ChatResponse(
        done=reason is not None, done_reason=reason,
        prompt_eval_count=tokens, eval_count=25 if reason else None,
        message={
            "role": "assistant", "content": text, "thinking": thinking,
            "tool_calls": [{"function": {"name": name, "arguments": args}} for name, args in calls],
        },
    )


class GenerationTests(unittest.TestCase):
    def setUp(self):
        with patch.dict(os.environ, OLLAMA_MODEL="local", OLLAMA_HOST="http://localhost:11434"):
            import agent
        self.agent = agent
        self.enterContext(patch.object(agent, "CONTEXT_WINDOW", 8192))
        self.enterContext(patch("context.reminder.git_branch", return_value="test"))
        self.chat = self.enterContext(patch.object(agent.client, "chat"))
        self.write = self.enterContext(patch.object(agent, "write_file", return_value="Written"))
        self.calls = [("write_file", {"path": "notes", "content": "Hello"})]
        self.events = []

    def run_prompt(self, *replies, goal="Explain the result"):
        self.chat.side_effect = replies
        return self.agent.generate(goal, on_event=lambda kind, data: self.events.append((kind, data)))

    def events_of(self, name):
        return [data for kind, data in self.events if kind == name]

    def test_first_call_budgets_everything_and_streams_visible_text(self):
        response = self.run_prompt([
            chunk(thinking="private"), chunk("Hello"), chunk(" world", reason="stop", tokens=3100),
        ])
        request = self.chat.call_args.kwargs
        self.assertTrue(request["stream"])
        self.assertIn("<env>", request["messages"][-1]["content"])
        size = estimate(request["messages"]) + estimate(request["tools"])
        budget, = self.events_of("budget")
        self.assertEqual(budget["input"], size)
        self.assertEqual(request["options"]["num_predict"], 8192 - size - 512)
        self.assertEqual(self.events_of("preview"), ["Hello", " world"])
        self.assertNotIn("private", str(self.events))
        self.assertEqual(response.message.content, "Hello world")
        self.assertEqual((response.prompt_eval_count, response.eval_count), (3100, 25))

    def test_oversized_goal_does_not_send_unbounded_first_call(self):
        result = self.run_prompt(goal="x" * 40000)
        self.chat.assert_not_called()
        self.assertIn("Too little context", result.message.content)

    def test_cutoff_keeps_only_tail_and_removes_overlap_across_chunks(self):
        draft = "Beginning. " + "word " * 400 + "final line"
        result = self.run_prompt(
            [chunk(draft, reason="length", tokens=3200)],
            [chunk("final"), chunk(" line"), chunk(" continued."), chunk(reason="stop", tokens=2600)],
        )
        self.assertEqual(result.message.content, draft + " continued.")
        self.assertEqual("".join(self.events_of("preview")), result.message.content)
        self.assertEqual(self.events_of("response"), [result])
        self.assertEqual(len(self.events_of("cutoff")), 1)
        self.assertEqual(result.prompt_eval_count, 2600)
        first, resumed = [call.kwargs for call in self.chat.call_args_list]
        self.assertEqual(first["messages"][:2], resumed["messages"][:2])
        self.assertFalse(resumed["tools"])
        self.assertNotIn("Beginning.", str(resumed["messages"]))
        self.assertTrue(resumed["messages"][-1]["content"].endswith(draft[-TAIL_CHARS:]))
        self.assertEqual(resumed["options"]["num_predict"], 8192 - self.events_of("budget")[1]["input"] - 512)

    def test_tool_then_cutoff_compacts_without_replaying_work(self):
        self.calls[0][1]["content"] = "x" * 5000
        result = self.run_prompt(
            [chunk(calls=self.calls), chunk(calls=self.calls, reason="stop")],
            [chunk("Notes were ", reason="length")],
            chunk("Created notes", reason="stop"),  # The non-streaming summarizer.
            [chunk("saved.", reason="stop")],
        )
        self.write.assert_called_once()
        self.assertEqual(result.message.content, "Notes were saved.")
        summary = self.chat.call_args_list[2].kwargs
        self.assertNotIn("Notes were", str(summary))
        resumed = self.chat.call_args.kwargs["messages"]
        self.assertEqual(resumed[1]["content"], "Explain the result")
        self.assertIn("Created notes", resumed[2]["content"])
        self.assertNotIn("tool_calls", str(resumed))

    def test_multiple_continuations_summarize_unchanged_tool_history_only_once(self):
        result = self.run_prompt(
            [chunk(calls=self.calls, reason="stop")],
            [chunk("First. ", reason="length")],
            chunk("Wrote notes.", reason="stop"),
            [chunk("Second. ", reason="length")],
            [chunk("Third.", reason="stop")],
        )
        self.assertEqual(result.message.content, "First. Second. Third.")
        self.write.assert_called_once()
        self.assertEqual(len(self.events_of("budget")), 4)

    def test_truncated_batch_missing_argument_or_missing_final_never_runs(self):
        incomplete = ("write_file", {"path": "second"})
        for stream in (
            [chunk(calls=self.calls), chunk(reason="length")],
            [chunk(calls=self.calls + [incomplete], reason="stop")],
            [chunk(calls=self.calls)],
        ):
            with self.subTest(stream=stream):
                result = self.run_prompt(stream)
                self.assertFalse(result.done)
                self.assertFalse(result.message.tool_calls)
                self.assertIn("Stopped", result.message.content)
                self.write.assert_not_called()

    def test_continuation_cannot_request_a_tool(self):
        result = self.run_prompt(
            [chunk("Partial answer", reason="length")],
            [chunk(calls=self.calls, reason="stop")],
        )
        self.write.assert_not_called()
        self.assertIn("Partial answer", result.message.content)
        self.assertIn("tool request", result.message.content)

    def test_structured_text_is_never_spliced(self):
        for text in ('{"name": "read_file",', '<tool_call>{"arguments":', '```json\n[1,'):
            with self.subTest(text=text):
                result = self.run_prompt([chunk(text, reason="length")])
                self.assertIn("Structured output", result.message.content)
                self.assertFalse(result.done)

    def test_failed_summary_and_insufficient_room_keep_partial_answer(self):
        result = self.run_prompt(
            [chunk(calls=self.calls, reason="stop")],
            [chunk("Answer " * 300, reason="length", tokens=8190)],
            ResponseError("summary failed"),
        )
        self.assertFalse(result.done)
        self.assertIn("Too little context", result.message.content)
        self.assertTrue(result.message.content.startswith("Answer " * 300))
        self.write.assert_called_once()
        self.assertEqual(self.chat.call_count, 3)

    def test_empty_or_repeated_continuation_stops(self):
        for repeated in ("", "still working"):
            with self.subTest(repeated=repeated):
                result = self.run_prompt(
                    [chunk("still working", reason="length")],
                    [chunk(repeated, reason="length")],
                )
                self.assertEqual(result.message.content.count("still working"), 1)
                self.assertIn("no new answer text", result.message.content)

    def test_repeated_cutoffs_are_bounded(self):
        streams = [[chunk(f"Part {i}. ", reason="length")] for i in range(MAX_CONTINUATIONS + 1)]
        result = self.run_prompt(*streams)
        self.assertIn("continuation limit", result.message.content)
        self.assertIn(f"Part {MAX_CONTINUATIONS}.", result.message.content)
        self.assertEqual(self.chat.call_count, MAX_CONTINUATIONS + 1)
