"""Prepare one bounded Ollama request at a time."""

from .compact import COMPACT_AT, COMPACT_TO, compact, summary_limit
from .history import ToolHistory, estimate, shorten_edits
from .memory import ProjectMemory
from .progress import TaskProgress


class PromptContext:
    def __init__(self, messages, history: ToolHistory, manager):
        self.messages = messages
        self.history = history
        self.progress = TaskProgress()
        self.memory = ProjectMemory(messages[1]["content"])
        self.manager = manager
        self.window = manager.window
        self.live_start = len(messages)
        self.extra_tokens = 0

    def prepare(self, reminders: list[dict], tools: list[dict], *, continuing: bool):
        """Budget the entire prompt, including parts we never store in history."""
        tool_tokens = estimate(tools) if tools else 0
        overhead = tool_tokens + self.extra_tokens + estimate(reminders)
        trigger = int(self.window * COMPACT_AT) - overhead
        target = int(self.window * COMPACT_TO) - overhead
        if continuing or estimate(self.messages) > trigger:
            self.reduce_history(target, trigger, continuing)

        prompt = self.messages + reminders
        self.live_start = len(self.messages)
        self.estimated = estimate(prompt) + tool_tokens
        used = self.estimated + self.extra_tokens

        # Leave space for template tokens and errors in the character estimate.
        margin = min(512, self.window // 16)
        remaining = self.window - used - margin
        if remaining < 128:
            return None

        self.manager.emit("budget", {
            "input": used, "window": self.window, "generation": remaining,
        })
        return {
            "model": self.manager.model,
            "messages": prompt,
            "tools": tools,
            "options": {"num_ctx": self.window, "num_predict": remaining},
            "stream": True,
        }

    def observe(self, actual: int | None):
        # Carry forward only the part that our estimate missed.
        if actual is not None:
            self.extra_tokens = max(0, actual - self.estimated)

    def reduce_history(self, target: int, trigger: int, continuing: bool):
        """Trim cheaply first. Give the newest results priority over the target."""
        emit = self.manager.emit
        edits = shorten_edits(self.messages)
        if edits:
            emit("compaction", f"Shortened large edit arguments · {edits}")
        shortened = self.history.strip(self.messages, self.live_start)
        if shortened:
            emit("compaction", f"Shortened older tool results · {shortened}")

        # A few short observations may cost less than the handoff itself.
        size = estimate(self.messages)
        older = estimate(self.messages[2:self.live_start])
        worth_summarizing = size > target and older > summary_limit(self.window)
        if continuing or size > trigger or worth_summarizing:
            self.summarize(target, continuing)

        # Only spill unseen results if we still exceed the trigger. Otherwise a
        # useful traceback could disappear just to hit the lower target.
        if estimate(self.messages) > trigger:
            dropped = self.history.fit(self.messages, trigger, self.live_start)
            if dropped:
                emit("compaction", f"Removed inline tool outputs · {dropped}")

    def summarize(self, target: int, continuing: bool):
        """Reserve room for the original goal and handoff before choosing a tail."""
        messages = self.messages
        if self.live_start <= 2:
            return
        if len(messages) == 3 and messages[2].get("content", "").startswith("<summary>"):
            return  # Repeated cutoffs have added no new history to summarize.

        prefix = estimate(messages[:2])
        recent = max(0, target - prefix - summary_limit(self.window))
        if continuing:
            recent = 0  # The answer draft already supplies the recent text.

        emit = self.manager.emit
        emit("compaction", "Compacting earlier work…")
        updated = compact(
            messages, self.manager.client, self.manager.model, self.window,
            keep_from=self.live_start, recent_budget=recent,
        )
        if updated is messages:
            emit("compaction", "No usable summary. Kept the trimmed history.")
            return

        live_count = len(messages) - self.live_start
        self.live_start = len(updated) - live_count
        self.messages = updated
        emit("compaction", f"History compacted · ~{estimate(messages):,} → ~{estimate(updated):,} tokens")
