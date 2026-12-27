"""Create a text file or replace its entire contents."""

from tools.sandbox import run_file_tool

WRITE_FILE_TOOL = {
    "type": "function",
    "function": {
        "name": "write_file",
        "description": (
            "Create a file or overwrite its entire contents. "
            "Use string_replace for partial edits."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the file to create or overwrite.",
                },
                "content": {
                    "type": "string",
                    "description": "The complete text to write to the file.",
                },
            },
            "required": ["path", "content"],
        },
    },
}


def write_file(path: str, content: str) -> str:
    """Write the supplied text exactly as given, including line endings."""
    return run_file_tool("write_file", path=path, content=content)
