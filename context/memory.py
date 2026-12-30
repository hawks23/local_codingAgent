"""Load project instructions and keep a local index of user-provided notes."""

import re
from pathlib import Path
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[1]
MAX_TOPICS = 24
TOPIC = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
SENSITIVE = re.compile(
    r"password|passphrase|secret|api[ _-]?key|private[ _-]?key|access[ _-]?token|"
    r"token\s*[:=]|bearer\s+|sk-[\w-]{12,}|[A-Za-z0-9_]{32,}",
    re.IGNORECASE,
)


def read_text(path: Path, limit: int) -> str:
    """Bound how much local context we read into a request."""
    if path.is_symlink() or not path.is_file():
        return ""
    with path.open(encoding="utf-8") as file:
        return file.read(limit).strip()


def project_instructions() -> str:
    try:
        rules = read_text(ROOT / "AGENT.md", 3000)
    except (OSError, UnicodeError):
        return ""
    return f"Project instructions from AGENT.md:\n{rules}" if rules else ""


def save_text(path: Path, text: str) -> None:
    """Replace a complete file so an interruption cannot leave a partial note."""
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete_on_close=False) as file:
        file.write(text)
        file.close()
        Path(file.name).replace(path)


def valid_topic(topic: str) -> bool:
    return topic != "memory" and len(topic) <= 48 and TOPIC.fullmatch(topic) is not None


class ProjectMemory:
    def __init__(self, request: str):
        self.request = request
        self.directory = ROOT / "memory"
        self.index = self.directory / "MEMORY.md"
        try:
            self.topics = self.load_topics()
        except (OSError, UnicodeError):
            # Keep answering, but never overwrite an unreadable index on save.
            self.topics = []

    def load_topics(self) -> list[str]:
        """Only local Markdown links are eligible. Never follow a path from the index."""
        if self.directory.is_symlink():
            return []
        topics = []
        for line in read_text(self.index, 4096).splitlines():
            match = re.fullmatch(r"- \[.*?\]\(([^)]+)\.md\)", line)
            if not match:
                continue
            topic = match[1]
            if not valid_topic(topic) or topic in topics:
                continue
            path = self.directory / f"{topic}.md"
            if path.is_file() and not path.is_symlink():
                topics.append(topic)
            if len(topics) == MAX_TOPICS:
                break
        return topics

    def prompt(self) -> str:
        """Show paths relative to the sandbox. Details stay on disk until read_file."""
        return "\n".join(f"- ../memory/{topic}.md" for topic in self.topics)

    def remember(self, topic: str, quote: str) -> str:
        """The model selects the fact. Only a quote from the original user can persist."""
        topic = topic.strip().lower()
        quote = quote.strip()
        if not valid_topic(topic):
            return "Error: use a short topic like test-framework, without a path or extension."
        if not quote or len(quote) > 400 or quote not in self.request or not quote.isprintable():
            return "Error: quote one line from the user's request exactly, up to 400 characters."
        if SENSITIVE.search(quote) or SENSITIVE.search(topic):
            return "Error: refusing to save possible credentials."
        try:
            return self.save(topic, quote)
        except (OSError, UnicodeError) as error:
            return f"Error saving memory: {error}"

    def save(self, topic: str, quote: str) -> str:
        note = self.directory / f"{topic}.md"
        if self.directory.is_symlink() or self.index.is_symlink() or note.is_symlink():
            return "Error: refusing to save memory through a symbolic link."
        current = self.load_topics()
        if topic not in current and len(current) >= MAX_TOPICS:
            return "Error: the memory index is full. Ask the user to review memory/MEMORY.md."
        if note.exists() and topic not in current:
            return "Error: an unindexed file already exists for this topic."

        topics = [topic] + [name for name in current if name != topic]
        links = [f"- [{name.replace('-', ' ')}]({name}.md)" for name in topics]
        self.directory.mkdir(mode=0o700, exist_ok=True)
        # A missing note is ignored on load, so an interrupted save can be retried.
        save_text(self.index, "# Project memory\n\n" + "\n".join(links) + "\n")
        save_text(note, f"# {topic.replace('-', ' ')}\n\n{quote}\n")
        self.topics = topics
        return f"Remembered {topic} in ../memory/{topic}.md"
