"""Reduce tool output locally before asking the model to summarize history."""

import json
from copy import deepcopy

from tools.sandbox import run_file_tool

CAP = 10_000
STUB = 300


def estimate(messages: list[dict]) -> int:
    """Approximate four characters per token for text Ollama hasn't counted yet."""
    return len(json.dumps(messages, ensure_ascii=False)) // 4


def shorten_edits(messages: list[dict]) -> int:
    """Replace large, successful edit payloads only in the working transcript."""
    changed = 0
    for index, message in enumerate(messages):
        calls = message.get("tool_calls", [])
        if not calls:
            continue

        # A previous request or the terminal may still reference the original.
        updated = deepcopy(message)
        for offset, call in enumerate(updated["tool_calls"], start=1):
            function = call["function"]
            if function["name"] not in ("write_file", "string_replace"):
                continue
            result = messages[index + offset]
            if not result["content"].startswith(("Wrote ", "Replaced ")):
                continue
            arguments = function["arguments"]
            for field in ("content", "old_str", "new_str"):
                size = len(arguments.get(field, ""))
                if size > 1000:
                    arguments[field] = f"[{size} characters omitted. Read the file if needed.]"
                    changed += 1
        messages[index] = updated
    return changed


class ToolHistory:
    """Keep temporary files and the protected history prefix local to one request."""

    def __init__(self):
        self.saved = {}
        self.locked = 2  # System prompt and original user request.

    def cap(self, text: str) -> str:
        """Show the beginning of a large result and keep the full text in the sandbox."""
        if len(text) <= CAP:
            return text
        return text[:CAP] + "\n\n" + self.save(text)

    def save(self, text: str) -> str:
        """Return a short reference the model can use to inspect the rest."""
        path = run_file_tool("save_output", content=text)
        if path.startswith("Error"):
            return "[Output trimmed. The full result could not be saved.]"

        note = f"[Full output in {path} until this request ends. Use sed or grep.]"
        self.saved[note] = path
        return note

    def saved_note(self, text: str) -> str:
        """Preserve the file pointer even when the preview has to shrink again."""
        last_line = text.rsplit("\n", 1)[-1]
        return last_line if last_line in self.saved else ""

    def sweep(self) -> None:
        """Remove only files created by this request."""
        if self.saved:
            run_file_tool("remove_outputs", paths=list(self.saved.values()))
            self.saved.clear()

    def strip(self, messages: list[dict], end: int) -> int:
        """Keep a short preview of older results the model has already seen."""
        changed = 0
        for index in range(self.locked, end):
            message = messages[index]
            if message["role"] != "tool":
                continue
            text = message["content"]
            if len(text) <= STUB:
                continue
            note = self.saved_note(text) or "[Output trimmed. Inspect the source again if needed.]"
            preview = text[:STUB] + "\n\n" + note
            if len(preview) < len(text):
                messages[index] = {**message, "content": preview}
                changed += 1
        return changed

    def fit(self, messages: list[dict], budget: int, live_start: int) -> int:
        """Drop output oldest first. Keep each result paired with its tool call."""
        excess = estimate(messages) - budget
        dropped = 0
        for index in range(self.locked, len(messages)):
            if excess <= 0:
                break
            message = messages[index]
            if message["role"] != "tool":
                continue
            text = message["content"]
            note = self.saved_note(text)
            if not note and index >= live_start:
                # Multiple results can overflow the window even below the individual cap.
                if len(text) <= STUB:
                    continue
                note = self.save(text)
            if not note:
                note = "[Output dropped to fit the context window.]"
            replacement = {**message, "content": note}
            saved = estimate([message]) - estimate([replacement])
            if saved > 0:
                messages[index] = replacement
                excess -= saved
                dropped += 1
        return dropped
