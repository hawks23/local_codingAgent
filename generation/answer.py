"""Continue only visible prose. Tool execution stays in the main loop."""

from ollama import ChatResponse

from context.budget import PromptContext
from context.reminder import environment_reminder
from .stream import complete_calls, read_stream

MAX_CONTINUATIONS = 3
TAIL_CHARS = 1200


def continuation_prompt(tail: str) -> dict:
    return {
        "role": "user",
        "content": (
            "Continue your answer to the original request exactly where it stopped. "
            "Return only new text. Do not repeat the ending, restart the task or call tools. "
            "The draft ends here:\n" + tail
        ),
    }


def structured(text: str) -> bool:
    """Ollama can expose a truncated tool request as unparsed text."""
    text = text.strip().lower()
    if text.startswith(("{", "[", "<", "```json", "```xml")):
        return True
    if "<tool_call" in text or "<function=" in text:
        return True
    # A model may introduce JSON or a code block with a sentence first.
    return text.count("```") % 2 == 1 or text.count("{") > text.count("}")


def stopped(draft: str, reason: str, response=None) -> ChatResponse:
    """Keep useful text and explain the stop, without returning executable calls."""
    if response is None:
        response = ChatResponse(message={"role": "assistant"})
    response.done = False
    response.message.tool_calls = []
    prefix = f"{draft}\n\n" if draft else ""
    response.message.content = f"{prefix}Stopped · {reason}"
    return response


def prepare_call(context: PromptContext, tools, todos, tail: str):
    manager = context.manager
    progress = context.progress.prompt(manager.delivery_summary())
    reminder = environment_reminder(
        todos.prompt(), manager.prompt(), progress, memory=context.memory.prompt()
    )
    if not tail:
        manager.emit("progress", {"observations": progress, "todos": todos.items})
        return context.prepare([reminder], tools, continuing=False)

    # Disable tools entirely when finishing an answer. Past actions stay in history.
    return context.prepare([reminder, continuation_prompt(tail)], [], continuing=True)


def get_reply(context: PromptContext, tools, todos) -> ChatResponse:
    """A draft belongs to this answer only. Never append it to tool history."""
    manager = context.manager
    draft = ""
    for attempt in range(MAX_CONTINUATIONS + 1):
        tail = draft[-TAIL_CHARS:]
        request = prepare_call(context, tools, todos, tail)
        if request is None:
            return stopped(
                draft, "Too little context remains after trimming. "
                "Shorten the request or increase CONTEXT_WINDOW.",
            )

        # A draft written before all reports arrive cannot be the final answer.
        preview = None if manager.outstanding() else manager.emit
        response = read_stream(manager.client.chat(**request), preview, tail)
        context.observe(response.prompt_eval_count)
        text = response.message.content or ""
        calls = response.message.tool_calls
        cutoff = response.done_reason == "length"

        if not response.done:
            partial = draft if draft and structured(text) else draft + text
            return stopped(partial, "The stream ended without a final chunk.", response)
        if calls:
            if draft or not complete_calls(response, tools):
                return stopped(
                    draft or text, "Unsafe or incomplete tool request. No tools ran in this call.", response,
                )
            return response

        if manager.outstanding():
            return response  # The main loop waits for reports and discards this draft.
        if (draft or cutoff) and structured(text):
            return stopped(draft or text, "Structured output cannot be continued safely.", response)
        if not text.strip() or draft.rstrip().endswith(text.strip()):
            return stopped(draft, "The model produced no new answer text.", response)

        draft += text
        if not cutoff:
            response.message.content = draft
            return response
        if attempt == MAX_CONTINUATIONS:
            return stopped(draft, "Reached the answer continuation limit.", response)

        manager.emit("cutoff", response)
