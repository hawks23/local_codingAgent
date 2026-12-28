"""Run a streamed answer through the agent, event encoder and Textual widgets."""

import os
import unittest
from importlib import import_module
from unittest.mock import patch

from textual.widgets import Collapsible, Markdown, Static

from tests.test_generation import chunk


class TerminalTests(unittest.IsolatedAsyncioTestCase):
    async def test_progress_updates_one_panel_and_can_be_cleared(self):
        with patch.dict(os.environ, OLLAMA_MODEL="local", OLLAMA_HOST="http://localhost:11434"):
            terminal = import_module("front-end.__main__")

        app = terminal.AgentTerminal()
        async with app.run_test():
            turn = terminal.Turn("Test my app")
            await app.transcript.mount(turn)
            step = {"content": "Run tests", "status": "in_progress"}
            await turn.show_event("progress", {"todos": [step], "observations": "Test failed"})
            self.assertIn("0/1", turn.progress.title)
            turn.progress.collapsed = False
            step["status"] = "done"
            await turn.show_event("progress", {"todos": [step], "observations": "Tests passed"})
            self.assertEqual(len(turn.query(Collapsible)), 1)
            self.assertFalse(turn.progress.collapsed)
            self.assertIn("1/1", turn.progress.title)
            self.assertNotIn("Test failed", turn.details.content)
            await turn.show_event("progress", {"todos": [], "observations": ""})
            self.assertFalse(turn.query(Collapsible))

    async def test_one_preview_becomes_one_answer(self):
        with patch.dict(os.environ, OLLAMA_MODEL="local", OLLAMA_HOST="http://localhost:11434"):
            import agent
            terminal = import_module("front-end.__main__")
            request = import_module("front-end.request")

        events = []

        def capture(kind, data):
            events.append((kind, request.event_data(kind, data)))

        streams = [
            [chunk(thinking="hidden"), chunk("A short ", reason="length", tokens=3100)],
            [chunk("answer."), chunk(reason="stop", tokens=2050)],
        ]
        with (
            patch.object(agent, "CONTEXT_WINDOW", 8192),
            patch.object(agent.client, "chat", side_effect=streams),
        ):
            agent.generate("Say something", on_event=capture)

        app = terminal.AgentTerminal()
        async with app.run_test() as pilot:
            turn = terminal.Turn("Say something")
            await app.transcript.mount(turn)
            for kind, data in events:
                await turn.show_event(kind, data)
                if kind == "budget":
                    self.assertIn("Context ~", turn.status.content)
                if kind == "preview":
                    self.assertEqual(len(turn.query(".preview")), 1)
                    self.assertNotIn("hidden", turn.preview.content)
            await pilot.pause()
            self.assertFalse(turn.query(".preview"))
            self.assertEqual(len(turn.query(Markdown)), 1)
            self.assertEqual(turn.query_one(Markdown).source, "A short answer.")
            labels = " ".join(str(item.content) for item in turn.query(Static))
            self.assertIn("Context 3,125 / 8,192", labels)
            self.assertIn("3,100 input", labels)
            self.assertIn("2,050 input", labels)
            self.assertNotIn("Context ~", labels)
