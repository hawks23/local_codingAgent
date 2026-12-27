"""Perform file operations inside the sandbox using only the system Python library."""

import json
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile


def save_output(content: str) -> str:
    """Create a private file for a large tool result inside the sandbox."""
    with NamedTemporaryFile(
        mode="w", dir=".tmp", prefix="output-", suffix=".txt",
        delete=False, encoding="utf-8", newline="",
    ) as file:
        file.write(content)
    return f".tmp/{Path(file.name).name}"


def remove_outputs(paths: list[str]) -> str:
    """Clean up the request's saved output without touching other scratch files."""
    for path in paths:
        Path(path).unlink(missing_ok=True)
    return "Removed saved outputs."


def read_file(path: str) -> str:
    """Return the entire file as a string, preserving its line endings."""
    # Show bytes that aren't valid UTF-8 as escape sequences like \xff.
    try:
        with open(path, encoding="utf-8", errors="backslashreplace", newline="") as file:
            return file.read()
    except OSError as error:
        return f"Error reading {path}: {error}"


def write_file(path: str, content: str) -> str:
    """Write the supplied text exactly as given, including line endings."""
    try:
        Path(path).write_text(content, encoding="utf-8", newline="")
    except OSError as error:
        return f"Error writing {path}: {error}"

    return f"Wrote {path}"


def string_replace(
    path: str,
    old_str: str,
    new_str: str,
    allow_multi_edit: bool = False,
) -> str:
    """Replace one exact match by default, or all matches when requested."""
    if not old_str:
        return "Error: old_str cannot be empty."

    file_path = Path(path)
    try:
        # Preserve the original line endings outside the edited text.
        with file_path.open(encoding="utf-8", newline="") as file:
            content = file.read()

        count = content.count(old_str)
        if count == 0:
            return f"Error: old_str was not found in {path}."
        if count > 1 and allow_multi_edit is not True:
            return (
                f"Error: old_str matches {count} times in {path}. "
                "Include more surrounding text or set allow_multi_edit to true to replace all matches."
            )

        updated = content.replace(old_str, new_str)
        file_path.write_text(updated, encoding="utf-8", newline="")
    except (OSError, UnicodeDecodeError) as error:
        return f"Error editing {path}: {error}"

    matches = "match" if count == 1 else "matches"
    return f"Replaced {count} {matches} in {path}"


if __name__ == "__main__":
    tools = {
        "save_output": save_output,
        "remove_outputs": remove_outputs,
        "read_file": read_file,
        "write_file": write_file,
        "string_replace": string_replace,
    }
    tool = tools[sys.argv[1]]
    arguments = json.load(sys.stdin)
    json.dump(tool(**arguments), sys.stdout)
