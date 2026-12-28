"""Collect one Ollama stream before allowing any tool to run."""

from ollama import ChatResponse


def trim_overlap(tail: str, text: str) -> str:
    """Skip an echoed ending, but allow a word to break across calls."""
    for size in range(min(len(tail), len(text)), 0, -1):
        if tail.endswith(text[:size]) and (size >= 4 or size == len(text)):
            return text[size:]
    return text


def read_stream(chunks, emit, tail: str = "") -> ChatResponse:
    """Preview only visible content. Keep the final chunk's usage and stop reason."""
    text = ""
    calls = []
    pending = ""
    # A continuation may echo the end of the draft across several chunks.
    checking_overlap = bool(tail)
    for chunk in chunks:
        for call in chunk.message.tool_calls or []:
            # Some servers repeat the same call on the final chunk.
            if call not in calls:
                calls.append(call)

        pending += chunk.message.content or ""
        if checking_overlap and not chunk.done and pending in tail:
            continue
        if checking_overlap:
            pending = trim_overlap(tail, pending)
            checking_overlap = False
        if pending:
            text += pending
            if emit:
                emit("preview", pending)
            pending = ""

        if chunk.done:
            chunk.message.content = text
            chunk.message.tool_calls = calls
            chunk.message.thinking = None
            return chunk

    # A disconnected stream must never authorize a partially received action.
    text += trim_overlap(tail, pending)
    return ChatResponse(done=False, message={"role": "assistant", "content": text})


def complete_calls(response: ChatResponse, tools) -> bool:
    """Check the whole batch before the first tool can have side effects."""
    if not response.done or response.done_reason not in (None, "stop", "tool_calls"):
        return False

    schemas = {tool["function"]["name"]: tool["function"]["parameters"] for tool in tools}
    types = {"string": str, "array": list, "boolean": bool}
    for call in response.message.tool_calls:
        function = call.function
        schema = schemas.get(function.name)
        if not schema:
            # Unknown tool names get the usual helpful dispatcher message.
            continue
        args = function.arguments
        if any(key not in args for key in schema["required"]):
            return False
        for key, value in args.items():
            field = schema["properties"].get(key)
            if not field or not isinstance(value, types[field["type"]]):
                return False
    return True
