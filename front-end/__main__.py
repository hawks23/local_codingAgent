"""Start the terminal with uv run python -m front-end from the project root."""

import asyncio
from pathlib import Path
from time import monotonic

from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Static, TextArea

from agent import model_name

from .request import ask_agent
from .trace import Turn


ROBOT = """[#ffd58a]▄[/]
▄▄▄█▄▄▄
█ [#ffffff]▀[/]   [#ffffff]▀[/] █
▀█▄▄▄▄▄█▀
▀   ▀"""

EXAMPLES = {
    "explore": "Give me a short tour of the agent repository in ../ and its main files.",
    "explain": "Read ../agent.py and explain how the tool loop works.",
    "review": "Review my uncommitted changes and flag any likely bugs.",
}


class AgentTerminal(App):
    CSS_PATH = Path(__file__).with_name("terminal.tcss")
    VERTICAL_BREAKPOINTS = [(0, "compact"), (24, "tall")]
    HORIZONTAL_BREAKPOINTS = [(0, "narrow"), (58, "wide")]
    BINDINGS = [
        Binding("enter", "send", priority=True),
        Binding("ctrl+j,shift+enter", "newline", priority=True),
        Binding("escape", "stop", priority=True),
        Binding("ctrl+l", "clear", priority=True),
        Binding("ctrl+q", "quit", priority=True),
        Binding("pageup", "page_up", priority=True),
        Binding("pagedown", "page_down", priority=True),
    ]

    def compose(self) -> ComposeResult:
        with Horizontal(id="header"):
            yield Static("[bold #73dfc1]❯_[/]  [bold]Local Agent[/]", id="brand")
            yield Static(f"/  {Path.cwd().name}", id="project", markup=False)
            yield Static(model_name, id="model", markup=False)

        with VerticalScroll(id="transcript"):
            with Vertical(id="welcome"):
                yield Static(ROBOT, id="robot")
                yield Static("What are we working on?", id="greeting")
                yield Button("Explore this project", id="explore")
                yield Button("Explain the agent loop", id="explain")
                yield Button("Review local changes", id="review")

        yield Static(id="activity")
        yield TextArea(
            placeholder="Ask about your code…",
            id="prompt",
            highlight_cursor_line=False,
        )
        yield Static(
            "[b]Enter[/] send   [b]Ctrl+J[/] newline   [b]Ctrl+L[/] clear   [b]Ctrl+Q[/] quit",
            id="keys",
        )

    def on_mount(self) -> None:
        self.transcript = self.query_one("#transcript", VerticalScroll)
        self.editor = self.query_one(TextArea)
        self.editor.border_title = "New prompt"
        self.editor.border_subtitle = "Fresh context each time"
        self.editor.focus()
        self.activity = self.query_one("#activity", Static)
        self.activity.display = False
        self.request = None

    def on_button_pressed(self, event: Button.Pressed) -> None:
        # Let the user edit an example before sending it.
        self.editor.load_text(EXAMPLES[event.button.id])
        self.editor.move_cursor(self.editor.document.end)
        self.editor.focus()

    def action_newline(self) -> None:
        self.editor.insert("\n")
        self.editor.focus()

    def action_page_up(self) -> None:
        self.transcript.scroll_page_up()

    def action_page_down(self) -> None:
        self.transcript.scroll_page_down()

    async def action_clear(self) -> None:
        if self.request is None:
            await self.transcript.remove_children(".turn")
            self.query_one("#welcome").display = True
            self.editor.focus()

    async def action_send(self) -> None:
        if isinstance(self.focused, Button):
            self.focused.press()
            return
        prompt = self.editor.text.strip()
        if not prompt or self.request is not None:
            return

        self.editor.clear()
        self.editor.focus()
        self.query_one("#welcome").display = False
        turn = Turn(prompt)
        await self.transcript.mount(turn)
        self.transcript.scroll_end(animate=False)
        self.request = self.run_agent(prompt, turn)

    def action_stop(self) -> None:
        if self.request is not None:
            self.request.cancel()

    @work
    async def run_agent(self, prompt: str, turn: Turn) -> None:
        self.activity.display = True

        def show_progress() -> None:
            elapsed = monotonic() - turn.started
            frame = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[int(elapsed * 10) % 10]
            active = []
            for panel in turn.subagents.values():
                if panel.status in ("running", "queued"):
                    panel.update_heading()
                    active.append(f"{panel.task_id} {panel.status}")
            status = "  ·  ".join(active)
            self.activity.update(f"{frame}  Working  {elapsed:.1f}s    [dim]Esc to stop[/]  {status}")

        show_progress()
        timer = self.set_interval(0.1, show_progress)
        try:
            await ask_agent(prompt, turn.show_event)
        except asyncio.CancelledError:
            await turn.mount(Static("Stopped", classes="usage"))
        except RuntimeError as error:
            await turn.mount(Static(str(error), markup=False, classes="error"))
        finally:
            timer.stop()
            for panel in turn.subagents.values():
                if panel.status in ("queued", "running"):
                    await panel.show_event("stopped", None)
            self.activity.display = False
            self.request = None
            # Start at the top of a long final answer, keeping the trace above it.
            if turn.query(".author"):
                heading = turn.query_one(".author")
                self.call_after_refresh(heading.scroll_visible, animate=False, top=True, immediate=True)
            else:
                self.transcript.scroll_end(animate=False)


if __name__ == "__main__":
    AgentTerminal().run()
