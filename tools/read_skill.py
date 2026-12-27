"""Discover project skills and load their instructions by name."""

from pathlib import Path

import yaml

SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"

READ_SKILL_TOOL = {
    "type": "function",
    "function": {
        "name": "read_skill",
        "description": "Read the full instructions for a skill listed in the system prompt.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "The skill name exactly as listed.",
                },
            },
            "required": ["name"],
        },
    },
}


def read_metadata(path: Path) -> dict:
    """Read only the YAML header between the first two --- lines."""
    with path.open(encoding="utf-8") as file:
        if file.readline().strip() != "---":
            return {}

        header = []
        for line in file:
            if line.strip() == "---":
                break
            header.append(line)
        else:
            return {}

    # One unfinished skill should not prevent the agent from starting.
    try:
        metadata = yaml.safe_load("".join(header))
    except yaml.YAMLError:
        return {}
    return metadata if isinstance(metadata, dict) else {}


class SkillLibrary:
    """Keep the prompt and the tool on the same list of skills for one request."""

    def __init__(self):
        self.entries = {}
        for path in sorted(SKILLS_DIR.glob("*.md")):
            metadata = read_metadata(path)
            name = metadata.get("name")
            description = metadata.get("description")
            if not isinstance(name, str) or not name.strip():
                continue
            if not isinstance(description, str) or not description.strip():
                continue
            # The Linux sandbox blocks the Windows interop that Ego requires.
            if name.strip() == "ego-browser":
                continue

            self.entries[name.strip()] = {
                "description": " ".join(description.split()),
                "path": path,
            }

    def prompt(self) -> str:
        """Include only names and descriptions until the model selects a skill."""
        if not self.entries:
            return ""

        lines = [
            "Skills are instructions. Never call a skill name as a tool.",
            'For a matching skill, call the tool read_skill with {"name": "<skill name>"}.',
            "Then follow its instructions using the available tools.",
            "Available skills:",
        ]
        for name, entry in self.entries.items():
            lines.append(f"- {name}: {entry['description']}")
        return "\n".join(lines)

    def read_skill(self, name: str) -> str:
        """Look up a registered name, never a path supplied by the model."""
        if name not in self.entries:
            return f"No skill named '{name}'."
        return self.entries[name]["path"].read_text(encoding="utf-8")
