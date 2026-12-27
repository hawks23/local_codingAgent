"""Track a short checklist for one agent request."""

STATUSES = ("pending", "in_progress", "done")

WRITE_TODOS_TOOL = {
    "type": "function",
    "function": {
        "name": "write_todos",
        "description": (
            "Track milestones only when a task needs progress tracking. "
            "Send the complete list on each update, or an empty list to clear it."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "todos": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "content": {
                                "type": "string",
                                "description": "A short, concrete step.",
                            },
                            "status": {
                                "type": "string",
                                "enum": list(STATUSES),
                            },
                        },
                        "required": ["content", "status"],
                    },
                },
            },
            "required": ["todos"],
        },
    },
}


class TodoList:
    def __init__(self):
        self.items = []

    def write_todos(self, todos: list[dict]) -> str:
        """Validate the whole update before replacing the current plan."""
        if not isinstance(todos, list):
            return "Error: send todos as a list of steps."

        updated = []
        for item in todos:
            if not isinstance(item, dict) or item.get("status") not in STATUSES:
                return "Error: each step needs a status of pending, in_progress, or done."

            content = item.get("content")
            if not isinstance(content, str) or not content.strip():
                return "Error: each step needs a non-empty content string."

            updated.append({"content": content.strip(), "status": item["status"]})

        if sum(item["status"] == "in_progress" for item in updated) > 1:
            return "Error: only one step can be in_progress at a time."

        self.items = updated
        if not self.items:
            return "Todo list cleared."

        # The next reminder includes the full list, so keep the tool result short.
        done = sum(item["status"] == "done" for item in self.items)
        return f"Todo list updated. {done} of {len(self.items)} steps done."

    def prompt(self) -> str:
        """Render the current steps for the end of the next model request."""
        return "\n".join(f"- [{item['status']}] {item['content']}" for item in self.items)
