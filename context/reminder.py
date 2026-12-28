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


def environment_reminder(todos: str = "", subagents: str = "") -> dict[str, str]:
    """Refresh the environment, current checklist and active investigations."""
    content = (
        "<env>\n"
        f"time: {datetime.now():%Y-%m-%d %H:%M}\n"
        f"git branch: {git_branch()}\n"
        f"tool working directory: {WORKSPACE}\n"
        "scratch directory: .tmp/\n"
        "</env>"
    )
    if todos:
        content += f"\n<todos>\n{todos}\n</todos>"
    if subagents:
        content += f"\n<subagents>\n{subagents}\n</subagents>"

    return {"role": "user", "content": content}
