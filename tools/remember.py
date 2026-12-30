"""Let the main agent select one durable fact from the user's request."""

REMEMBER_TOOL = {
    "type": "function",
    "function": {
        "name": "remember",
        "description": (
            "Save a lasting user preference, correction or project decision for future requests. "
            "Reuse the same topic to replace an outdated note."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "topic": {
                    "type": "string",
                    "description": "A short, stable name like test-framework or explanation-style.",
                },
                "quote": {
                    "type": "string",
                    "description": "One exact excerpt from the current user's request, up to 400 characters.",
                },
            },
            "required": ["topic", "quote"],
        },
    },
}
