"""Read a local file and return its contents to the model."""

from tools.sandbox import run_file_tool

READ_FILE_TOOL = {
    "type": "function",
    "function": {
        "name": "read_file",
        "description": "Read a file and return its full contents as a string.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Absolute file path or a path relative to the current working directory.",
                },
            },
            "required": ["path"],
        },
    },
}


def read_file(path: str) -> str:
    """Return the entire file as a string, preserving its line endings."""
    return run_file_tool("read_file", path=path)
