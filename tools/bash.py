"""Run Bash commands and return their output to the model."""

from tools.sandbox import run_in_sandbox

# This schema tells the model how to request the tool; it does not execute it.
BASH_TOOL = {
    "type": "function",
    "function": {
        "name": "bash",
        "description": (
            "Run a Bash command in the sandbox workspace and return "
            "its exit code, stdout, and stderr. Each call starts a new shell."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "The Bash command to execute",
                },
            },
            "required": ["command"],
        },
    },
}


def bash(command: str, *, read_only: bool = False) -> str:
    """Start a new shell in the workspace for each command."""
    result = run_in_sandbox(
        ["/bin/bash", "--noprofile", "--norc", "-c", command],
        read_only=read_only,
    )

    # Include errors so the model can understand why a command failed.
    return (
        f"Exit code: {result.returncode}\n"
        f"stdout:\n{result.stdout}\n"
        f"stderr:\n{result.stderr}"
    )
