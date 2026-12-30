"""Run a prompt against the local Ollama server."""

import os
from pathlib import Path

from dotenv import load_dotenv
from ollama import ChatResponse, Client

from context.budget import PromptContext
from context.history import ToolHistory
from context.memory import project_instructions
from context.prompt import SYSTEM_PROMPT
from generation.answer import get_reply
from subagents.manager import SubagentManager
from tools.bash import BASH_TOOL, bash
from tools.read_file import READ_FILE_TOOL, read_file
from tools.read_skill import READ_SKILL_TOOL, SkillLibrary
from tools.remember import REMEMBER_TOOL
from tools.string_replace import STRING_REPLACE_TOOL, string_replace
from tools.task import TASK_TOOL
from tools.wait_for_agent import WAIT_FOR_AGENT_TOOL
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
    WRITE_TODOS_TOOL, STRING_REPLACE_TOOL, READ_SKILL_TOOL, REMEMBER_TOOL,
    TASK_TOOL, WAIT_FOR_AGENT_TOOL,
]


def generate(prompt: str, *, on_event=None) -> ChatResponse:
    """Return the final response and optionally report each step of the loop."""
    history = ToolHistory()
    manager = SubagentManager(client, model_name, CONTEXT_WINDOW, on_event)
    try:
        return run_agent(prompt, history, manager)
    finally:
        manager.close()
        history.sweep()


def run_tools(calls, available_tools, skills, on_event):
    """Dispatch in order. The task tool returns immediately after scheduling work."""
    for call in calls:
        function = call.function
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
            result = f"Unknown tool '{name}'. Available tools: {', '.join(available_tools)}."
        yield function, result


def run_agent(prompt: str, history: ToolHistory, manager: SubagentManager) -> ChatResponse:
    """Run tool rounds, keeping only the working history needed by the model."""
    on_event = manager.emit
    # Discover skills once so the system prompt stays stable across tool calls.
    skills = SkillLibrary()
    todos = TodoList()
    system_prompt = f"{SYSTEM_PROMPT}\n\n{project_instructions()}\n\n{skills.prompt()}".strip()
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": prompt},
    ]
    context = PromptContext(messages, history, manager)
    available_tools = {
        "bash": bash,
        "read_file": read_file,
        "write_file": write_file,
        "write_todos": todos.write_todos,
        "string_replace": string_replace,
        "read_skill": skills.read_skill,
        "remember": context.memory.remember,
        "task": manager.spawn,
        "wait_for_agent": manager.wait_for_agent,
    }

    while True:
        # A background report is new evidence, separate from the task acknowledgement.
        for report in manager.collect_results():
            context.messages.append({"role": "user", "content": history.cap(report)})

        response = get_reply(context, TOOLS, todos)
        if response.done and not response.message.tool_calls and manager.outstanding():
            on_event("waiting", response)
            manager.wait_for_next()
            continue

        on_event("response", response)
        if not response.message.tool_calls:
            return response

        # Only a complete, validated batch can reach the dispatcher.
        context.messages.append(response.message.model_dump(exclude_none=True))
        for function, result in run_tools(response.message.tool_calls, available_tools, skills, on_event):
            on_event("tool_result", result)
            context.progress.record(function.name, function.arguments, result)
            context.messages.append({
                "role": "tool",
                "tool_name": function.name,
                "content": history.cap(result),
            })


if __name__ == "__main__":
    # The terminal package has a hyphen in its name.
    from importlib import import_module

    import_module("front-end.console").run_example(generate)
