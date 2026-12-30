"""Build the environment reminder for the next model call."""

import subprocess
from datetime import datetime

from tools.sandbox import WORKSPACE


def git_branch() -> str:
    """Return the current branch when Git can identify it."""
    try:
        result = subprocess.run(
            ["git", "branch", "--show-current"],
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        return "(unavailable)"

    if result.returncode != 0:
        return "(unavailable)"
    return result.stdout.strip() or "(detached)"


def environment_reminder(
    todos: str = "", subagents: str = "", progress: str = "", memory: str = ""
) -> dict[str, str]:
    """Rebuild live task state each call so compaction cannot overwrite it."""
    content = (
        "<env>\n"
        f"time: {datetime.now():%Y-%m-%d %H:%M}\n"
        f"git branch: {git_branch()}\n"
        f"tool working directory: {WORKSPACE}\n"
        "scratch directory: .tmp/\n"
        "</env>"
    )
    if memory:
        content += f"\n<memory_index>\n{memory}\n</memory_index>"
    if progress:
        content += f"\n<task_state>\n{progress}\n</task_state>"
    if todos:
        content += f"\n<todos>\n{todos}\n</todos>"
    if subagents:
        content += f"\n<subagents>\n{subagents}\n</subagents>"

    return {"role": "user", "content": content}
