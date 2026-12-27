"""Make targeted edits to a text file using exact string matching."""

from tools.sandbox import run_file_tool

STRING_REPLACE_TOOL = {
    "type": "function",
    "function": {
        "name": "string_replace",
        "description": (
            "Replace exact text in an existing file. "
            "Include surrounding lines to make the match unique."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the file to edit.",
                },
                "old_str": {
                    "type": "string",
                    "description": "Exact text to find, including indentation and line breaks.",
                },
                "new_str": {
                    "type": "string",
                    "description": "Replacement text. Use an empty string to delete the match.",
                },
                "allow_multi_edit": {
                    "type": "boolean",
                    "description": "Set to true only when every match should be replaced.",
                    "default": False,
                },
            },
            "required": ["path", "old_str", "new_str"],
        },
    },
}


def string_replace(
    path: str,
    old_str: str,
    new_str: str,
    allow_multi_edit: bool = False,
) -> str:
    """Replace one exact match by default, or all matches when requested."""
    return run_file_tool(
        "string_replace",
        path=path,
        old_str=old_str,
        new_str=new_str,
        allow_multi_edit=allow_multi_edit,
    )
