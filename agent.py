"""Run a prompt against the local Ollama server."""

import os
from itertools import groupby
from pathlib import Path

from dotenv import load_dotenv
from ollama import ChatResponse, Client

from context.compact import COMPACT_AT, compact
from context.prompt import SYSTEM_PROMPT
from context.reminder import environment_reminder
from context.history import ToolHistory, estimate
from subagents.explorer import TASK_TOOL, run_tasks
from tools.bash import BASH_TOOL, bash
from tools.read_file import READ_FILE_TOOL, read_file
from tools.read_skill import READ_SKILL_TOOL, SkillLibrary
from tools.string_replace import STRING_REPLACE_TOOL, string_replace
from tools.write_file import WRITE_FILE_TOOL, write_file
from tools.write_todos import WRITE_TODOS_TOOL, TodoList

# Read settings from the .env file next to this script.
env_path = Path(__file__).parent / ".env"
load_dotenv(env_path)

model_name = os.environ["OLLAMA_MODEL"]
client = Client(host=os.environ["OLLAMA_HOST"])
CONTEXT_WINDOW = int(os.getenv("CONTEXT_WINDOW", "8192"))
TOOLS = [
    BASH_TOOL, READ_FILE_TOOL, WRITE_FILE_TOOL,
    WRITE_TODOS_TOOL, STRING_REPLACE_TOOL, READ_SKILL_TOOL, TASK_TOOL,
]

def generate(prompt: str, *, on_event=None) -> ChatResponse:
    """Return the final response and optionally report each step of the loop."""
    history = ToolHistory()
    try:
        return run_agent(prompt, history, on_event)
    finally:
        history.sweep()


def prepare_history(messages, history, round_start, budget, on_event):
    """Try local reductions first. Ask the model for a summary only if needed."""
    if estimate(messages) <= budget:
        return messages

    shortened = history.strip(messages, round_start)
    if shortened and on_event:
        on_event("compaction", f"Shortened older tool results · {shortened}")

    # Keep the previews for the summarizer if dropping them alone isn't enough.
    fitted = messages.copy()
    dropped = history.fit(fitted, budget, round_start)
    if estimate(fitted) <= budget:
        if dropped and on_event:
            on_event("compaction", f"Removed inline tool outputs · {dropped}")
        return fitted

    if on_event:
        on_event("compaction", "Compacting earlier work…")
    updated = compact(messages, client, model_name, CONTEXT_WINDOW, keep_from=round_start)
    if updated is messages:
        if on_event:
            on_event("compaction", "No usable summary. Kept the trimmed history.")
        return fitted

    # Keep the rebuilt prefix stable. Only the latest tool round is still live.
    live_count = len(messages) - round_start
    history.locked = len(updated) - live_count
    updated[history.locked:] = fitted[round_start:]
    if on_event:
        before, after = estimate(messages), estimate(updated)
        on_event("compaction", f"History compacted · ~{before:,} → ~{after:,} tokens")
    return updated


def run_tools(calls, available_tools, skills, on_event):
    """Only adjacent exploration requests can overlap. Other tools run in order."""
    functions = [call.function for call in calls]
    for delegated, group in groupby(enumerate(functions, 1), key=lambda item: item[1].name == "task"):
        if delegated:
            batch = list(group)
            if on_event:
                for _, function in batch:
                    on_event("tool_call", function)
            for report in run_tasks(batch, client, model_name, CONTEXT_WINDOW, on_event):
                yield "task", report
            continue

        for _, function in group:
            if on_event:
                on_event("tool_call", function)
            name = function.name
            if name in available_tools:
                result = available_tools[name](**function.arguments)
            elif name in skills.entries:
                result = (
                    f"'{name}' is a skill. No action was performed. "
                    f'Call read_skill with {{"name": "{name}"}} first.'
                )
            else:
                result = f"Unknown tool '{name}'. Available tools: {', '.join(available_tools)}, task."
            yield name, result


def run_agent(prompt: str, history: ToolHistory, on_event) -> ChatResponse:
    """Run tool rounds, keeping only the working history needed by the model."""
    # Discover skills once so the system prompt stays stable across tool calls.
    skills = SkillLibrary()
    todos = TodoList()
    system_prompt = f"{SYSTEM_PROMPT}\n\n{skills.prompt()}".strip()
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": prompt},
    ]
    available_tools = {
        "bash": bash,
        "read_file": read_file,
        "write_file": write_file,
        "write_todos": todos.write_todos,
        "string_replace": string_replace,
        "read_skill": skills.read_skill,
    }

    limit = int(CONTEXT_WINDOW * COMPACT_AT)
    tool_tokens = estimate(TOOLS)
    reminder = environment_reminder(todos.prompt())
    while True:
        response = client.chat(
            model=model_name,
            messages=messages + [reminder],
            tools=TOOLS,
            options={"num_ctx": CONTEXT_WINDOW},
            stream=False,
        )

        if on_event:
            on_event("response", response)

        if not response.message.tool_calls:
            break

        # Keep the model's requests together with the results that follow them.
        round_start = len(messages)
        messages.append(response.message.model_dump(exclude_none=True))
        for name, result in run_tools(response.message.tool_calls, available_tools, skills, on_event):
            if on_event:
                on_event("tool_result", result)

            messages.append({
                "role": "tool",
                "tool_name": name,
                "content": history.cap(result),
            })

        # Reserve space for the next reminder and account for Ollama's measured
        # prompt size when it exceeds our estimate of the previous history.
        reminder = environment_reminder(todos.prompt())
        overhead = (response.prompt_eval_count or 0) - estimate(messages[:round_start])
        budget = limit - max(overhead, tool_tokens + estimate([reminder]))
        messages = prepare_history(messages, history, round_start, budget, on_event)

    return response


if __name__ == "__main__":
    # A small example to try with: uv run agent.py
    user_prompt = "What LLM is being used in llm.py ?"
    response = generate(user_prompt)
    print(response.message.content)

    # Older Ollama versions may not report how many prompt tokens were cached.
    cached_tokens = getattr(response, "prompt_eval_cached_count", None)

    # These counts describe the final model response, not the entire tool exchange.
    print(f"\nPrompt tokens: {response.prompt_eval_count}")
    print(f"Completion tokens: {response.eval_count}")
    print(f"Cached tokens: {cached_tokens if cached_tokens is not None else 'unavailable'}")
