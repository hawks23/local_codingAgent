"""Run a prompt against the local Ollama server."""

import os
from pathlib import Path

from dotenv import load_dotenv
from ollama import ChatResponse, Client

from tools.bash import BASH_TOOL, bash
from tools.read_file import READ_FILE_TOOL, read_file

# Read settings from the .env file next to this script.
env_path = Path(__file__).parent / ".env"
load_dotenv(env_path)

model_name = os.environ["OLLAMA_MODEL"]
client = Client(host=os.environ["OLLAMA_HOST"])

SYSTEM_PROMPT = """You are a friendly assistant. Respond to the user's questions.
Tools start in workspace/ with no network. Use .tmp/ for scratch files.
The agent repository is read-only one level up, for example ../llm.py."""

def generate(prompt: str) -> ChatResponse:
    """Return the full response, including the answer and token counts."""
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ]
    available_tools = {"bash": bash, "read_file": read_file}

    # The schemas tell the model which tools it can request and what arguments to send.
    response = client.chat(
        model=model_name,
        messages=messages,
        tools=[BASH_TOOL, READ_FILE_TOOL],
        stream=False,
    )

    if response.message.tool_calls:
        messages.append(response.message)

        # Execute the requested tools and add their results to the conversation.
        for tool_call in response.message.tool_calls:
            tool = available_tools[tool_call.function.name]
            result = tool(**tool_call.function.arguments)
            messages.append({
                "role": "tool",
                "tool_name": tool_call.function.name,
                "content": result,
            })

        # Ask for the final answer using the tool results.
        response = client.chat(model=model_name, messages=messages, tools=[BASH_TOOL, READ_FILE_TOOL], stream=False)

    return response


if __name__ == "__main__":
    # A small example to try with: uv run llm.py
    user_prompt = "What is the system prompt used inside llm.py ?"
    response = generate(user_prompt)
    print(response.message.content)

    # Older Ollama versions may not report how many prompt tokens were cached.
    cached_tokens = getattr(response, "prompt_eval_cached_count", None)

    # These counts describe the final model response, not the entire tool exchange.
    print(f"\nPrompt tokens: {response.prompt_eval_count}")
    print(f"Completion tokens: {response.eval_count}")
    print(f"Cached tokens: {cached_tokens if cached_tokens is not None else 'unavailable'}")
