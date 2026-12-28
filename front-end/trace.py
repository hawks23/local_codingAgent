"""Render one prompt, its model and tool calls, and the final answer."""

import json
from html import unescape
from time import monotonic

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import Button, Collapsible, Markdown, Static


def usage(response: dict, window: int | None = None) -> str:
    """Show the counts reported for this model call, including zeroes."""
    parts = []
    prompt = response.get("prompt_eval_count")
    output = response.get("eval_count")
    if window and prompt is not None and output is not None:
        parts.append(f"Context {prompt + output:,} / {window:,}")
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

    def __init__(self, task_id: str, description: str):
        self.heading = Static("", markup=False, classes="tool-call")
        super().__init__(self.heading, classes="subagent")
        self.task_id = task_id
        self.description = description
        self.status = "queued"
        self.started = monotonic()
        self.calls = 0
        self.update_heading()

    def update_heading(self):
        elapsed = monotonic() - self.started
        self.heading.update(
            f"{self.task_id}  ·  {self.status.capitalize()}  ·  {elapsed:.1f}s  ·  {self.description}"
        )

    async def show_event(self, kind, data):
        if kind in ("running", "completed", "failed", "stopped"):
            self.status = kind
            self.update_heading()
            if kind in ("completed", "failed"):
                await self.mount(ToolResult(data, label="Subagent report"))
        elif kind == "response":
            self.calls += 1
            counts = usage(data)
            label = f"Exploration call {self.calls}"
            if counts:
                label += f"  ·  {counts}"
            await self.mount(Static(label, classes="usage"))
            message = data["message"]
            # The completion event displays the final report.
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
        self.subagents = {}
        self.preview = None
        self.draft = ""
        self.status = None
        self.budget = {}
        self.progress = None

    async def show_progress(self, data: dict):
        """Keep one expandable snapshot under the prompt, even after compaction."""
        todos = data["todos"]
        observations = unescape(data["observations"])
        if not todos and not observations:
            if self.progress is not None:
                await self.progress.remove()
                self.progress = None
            return

        title = "Task progress"
        if todos:
            done = sum(item["status"] == "done" for item in todos)
            title += f"  ·  {done}/{len(todos)} steps done"
        lines = [f"[{item['status']}] {item['content']}" for item in todos]
        if observations:
            lines.append(observations)
        if self.progress is None:
            self.details = Static("", markup=False)
            self.progress = Collapsible(self.details, title=title)
            await self.mount(self.progress, after=self.query_one(".question"))
        self.progress.title = title
        self.details.update("\n".join(lines))

    async def start_call(self, budget: dict):
        self.call_number += 1
        self.tool_number = 0
        self.budget = budget
        self.call_chars = 0
        self.status = Static("", classes="usage")
        self.show_estimate()
        await self.mount(self.status, before=self.preview)

    def show_estimate(self):
        # Only visible text can be counted locally while generation is in progress.
        used = self.budget["input"] + self.call_chars // 4
        self.status.update(
            f"Call {self.call_number}  ·  Context ~{used:,} / {self.budget['window']:,}"
            f"  ·  Output limit {self.budget['generation']:,}"
        )

    async def show_preview(self, text: str):
        if self.preview is None:
            self.preview = Static("", markup=False, classes="preview")
            await self.mount(self.preview)
        self.draft += text
        self.call_chars += len(text)
        self.preview.update(self.draft)
        self.show_estimate()

    async def finish_call(self, kind, data):
        # Replace the live estimate with the numbers from Ollama's final chunk.
        counts = usage(data, self.budget.get("window"))
        if kind == "cutoff":
            self.status.update(f"Call {self.call_number} reached its limit  ·  {counts}")
            self.status = None
            return

        if self.preview is not None:
            await self.preview.remove()
            self.preview = None
            self.draft = ""

        if kind == "waiting":
            self.status.update(f"Call {self.call_number} waiting for reports  ·  {counts}")
        else:
            if self.status is not None:
                await self.status.remove()
            await self.show_response(data, counts)
        self.status = None

    async def show_event(self, kind: str, data) -> None:
        """Append events in the order they happen, including multiple tools per reply."""
        if kind == "progress":
            await self.show_progress(data)
        elif kind == "budget":
            await self.start_call(data)
        elif kind == "preview":
            await self.show_preview(data)
        elif kind in ("response", "waiting", "cutoff"):
            await self.finish_call(kind, data)
        elif kind == "tool_call":
            self.tool_number += 1
            number = f"{self.call_number}.{self.tool_number}"
            arguments = tool_arguments(data["name"], data["arguments"])
            label = f"{number}  {data['name']}  {arguments}"
            await self.mount(Static(label, markup=False, classes="tool-call"))
        elif kind == "subagent":
            task_id = data["id"]
            if data["kind"] == "queued":
                panel = SubagentTrace(task_id, data["data"])
                self.subagents[task_id] = panel
                await self.mount(panel)
            else:
                await self.subagents[task_id].show_event(data["kind"], data["data"])
        elif kind == "tool_result":
            await self.mount(ToolResult(data))
        elif kind == "compaction":
            await self.mount(Static(data, markup=False, classes="usage"), before=self.preview)

        # Follow each new step until the final answer is ready.
        self.parent.scroll_end(animate=False)

    async def show_response(self, response: dict, counts: str) -> None:
        message = response["message"]
        content = message.get("content")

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
            title = "Final answer" if response.get("done") else "Stopped"
            if self.call_number:
                title += f"  ·  Call {self.call_number}"
            await self.mount(
                Static(f"◆  {title}", classes="author"),
                Markdown(content or "_No answer returned._", open_links=False),
                Static(summary, classes="usage"),
            )
