"""Describe the main agent's background exploration tool."""

TASK_TOOL = {
    "type": "function",
    "function": {
        "name": "task",
        "description": (
            "Start a read-only investigation in the background. Returns a task ID "
            "immediately. Continue other work while the report is delivered automatically."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "description": {
                    "type": "string",
                    "description": "A self-contained question, where to look and what to report.",
                },
            },
            "required": ["description"],
        },
    },
}
