"""Describe how to wait for a dependency that is still running."""

WAIT_FOR_AGENT_TOOL = {
    "type": "function",
    "function": {
        "name": "wait_for_agent",
        "description": (
            "Wait for one background investigation or all outstanding investigations. "
            "Use only when you cannot proceed without the results."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "task_id": {
                    "type": "string",
                    "description": "An ID returned by task, such as agent_01, or 'all'.",
                },
            },
            "required": ["task_id"],
        },
    },
}
