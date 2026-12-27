"""Render one prompt, its model and tool calls, and the final answer."""

import json
from time import monotonic

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import Button, Markdown, Static


def usage(response: dict) -> str:
    """Show the counts reported for this model call, including zeroes."""
    parts = []
    for label, field in [
        ("input", "prompt_eval_count"),
        ("output", "eval_count"),
        ("cached", "prompt_eval_cached_count"),
    ]:
        count = response.get(field)
        if count is not None:
            parts.append(f"{count:,} {label}")
    return "  ·  ".join(parts)


def tool_arguments(name: str, arguments: dict) -> str:
    """Display todo updates as a checklist while keeping other arguments as JSON."""
    todos = arguments.get("todos")
    if name == "write_todos" and isinstance(todos, list) and todos:
        if all(isinstance(item, dict) and "content" in item and "status" in item for item in todos):
            return "\n" + "\n".join(f"  [{item['status']}] {item['content']}" for item in todos)

    return json.dumps(arguments, ensure_ascii=False)


class ToolResult(Vertical):
    """Keep long file reads compact without discarding the full output."""

    def __init__(self, result: str, label: str = "Result"):
        super().__init__(classes="result")
        self.label = label
        self.output = result or "(empty result)"
        lines = self.output[:1200].splitlines(keepends=True)
        self.preview = "".join(lines[:8])
        self.expanded = False

    def compose(self) -> ComposeResult:
        # File contents and shell output are literal text, even if they contain markup.
        yield Static(self.label, classes="result-label")
        yield Static(self.preview.rstrip("\r\n"), markup=False, classes="output")
        if self.preview != self.output:
            yield Button("▸ Show full result")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.expanded = not self.expanded
        text = self.output if self.expanded else self.preview
        self.query_one(".output", Static).update(text.rstrip("\r\n"))
        event.button.label = "▾ Collapse result" if self.expanded else "▸ Show full result"
        self.call_after_refresh(self.scroll_visible, animate=False, top=True, immediate=True)


class SubagentTrace(Vertical):
    """Group each explorer's events even when other explorers finish first."""

    def __init__(self, number: str, description: str):
        heading = f"{number}  Subagent · {description}"
        super().__init__(Static(heading, markup=False, classes="tool-call"), classes="subagent")
        self.calls = 0

    async def show_event(self, kind, data):
        if kind == "response":
            self.calls += 1
            counts = usage(data)
            label = f"Exploration call {self.calls}"
            if counts:
                label += f"  ·  {counts}"
            await self.mount(Static(label, classes="usage"))
            message = data["message"]
            # The final report is already displayed as the parent task's result.
            if message.get("tool_calls") and message.get("content"):
                await self.mount(Markdown(message["content"], open_links=False))
        elif kind == "tool_call":
            arguments = tool_arguments(data["name"], data["arguments"])
            await self.mount(Static(f"{data['name']}  {arguments}", markup=False, classes="tool-call"))
        elif kind == "tool_result":
            await self.mount(ToolResult(data))


class Turn(Vertical):
    def __init__(self, prompt: str):
        super().__init__(Static(prompt, markup=False, classes="question"), classes="turn")
        self.started = monotonic()
        self.call_number = 0
        self.tool_number = 0
        self.result_number = 0
        self.subagents = {}

    async def show_event(self, kind: str, data) -> None:
        """Append events in the order they happen, including multiple tools per reply."""
        if kind == "response":
            await self.show_response(data)
        elif kind == "tool_call":
            self.tool_number += 1
            number = f"{self.call_number}.{self.tool_number}"
            if data["name"] == "task":
                panel = SubagentTrace(number, data["arguments"].get("description", ""))
                self.subagents[self.tool_number] = panel
                await self.mount(panel)
            else:
                arguments = tool_arguments(data["name"], data["arguments"])
                label = f"{number}  {data['name']}  {arguments}"
                await self.mount(Static(label, markup=False, classes="tool-call"))
        elif kind == "subagent":
            panel = self.subagents[data["index"]]
            await panel.show_event(data["kind"], data["data"])
        elif kind == "tool_result":
            self.result_number += 1
            panel = self.subagents.get(self.result_number)
            if panel is not None:
                await panel.mount(ToolResult(data, label="Subagent report"))
            else:
                await self.mount(ToolResult(data))
        elif kind == "compaction":
            await self.mount(Static(data, markup=False, classes="usage"))

        # Follow each new step until the final answer is ready.
        self.parent.scroll_end(animate=False)

    async def show_response(self, response: dict) -> None:
        self.call_number += 1
        self.tool_number = 0
        self.result_number = 0
        self.subagents.clear()
        message = response["message"]
        content = message.get("content")
        counts = usage(response)

        if message.get("tool_calls"):
            label = f"◇  Model call {self.call_number}"
            if not content:
                label += "  ·  Tool request only"
            if counts:
                label += f"  ·  {counts}"
            await self.mount(Static(label, classes="model-call"))
            if content:
                await self.mount(Markdown(content, open_links=False))
        else:
            elapsed = monotonic() - self.started
            summary = f"{elapsed:.1f}s total"
            if counts:
                summary += f"  ·  {counts}"
            await self.mount(
                Static(f"◆  Final answer  ·  Call {self.call_number}", classes="author"),
                Markdown(content or "_No answer returned._", open_links=False),
                Static(summary, classes="usage"),
            )
